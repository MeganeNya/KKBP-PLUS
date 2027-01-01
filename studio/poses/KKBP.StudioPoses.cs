// KKBP Studio Poses: applies every pose in UserData/Studio/pose to the selected character,
// lets the game solve it (FK, IK, base animation) and records the resulting bone rotations
// for Blender's "CharaStudio pose library". The character's pose is restored at the end.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using BepInEx;
using BepInEx.Configuration;
using UnityEngine;

[BepInPlugin("codex.kkbp.studioposes", "KKBP Studio Poses", "1.20.0")]
[BepInProcess("CharaStudio")]
public sealed partial class StudioPoses : BaseUnityPlugin
{
    // Bones Blender needs, parents before children.
    static readonly string[] BoneNames = BuildBoneNames();

    static string[] BuildBoneNames()
    {
        var names = new List<string> { "cf_j_hips", "cf_j_waist01", "cf_j_waist02",
            "cf_j_spine01", "cf_j_spine02", "cf_j_spine03", "cf_j_neck", "cf_j_head" };
        foreach (var s in new[] { "_L", "_R" })
        {
            names.AddRange(new[] { "cf_j_shoulder", "cf_j_arm00", "cf_j_forearm01", "cf_j_hand" }.Select(n => n + s));
            foreach (var f in new[] { "thumb", "index", "middle", "ring", "little" })
                for (int i = 1; i <= 3; i++) names.Add("cf_j_" + f + "0" + i + s);
            names.AddRange(new[] { "cf_j_thigh00", "cf_j_leg01", "cf_j_foot", "cf_j_toes" }.Select(n => n + s));
        }
        return names.ToArray();
    }

    const string WaistBone = "cf_s_waist01";

    ConfigEntry<KeyboardShortcut> _hotkey;
    ConfigEntry<bool> _previews;
    ConfigEntry<int> _previewSize;
    bool _running, _poseJob;
    string _status;
    float _statusUntil;
    Color _statusColor = Color.white;


    void Awake()
    {
        BustPhysicsExport.Install(Logger);
        ExpressionTable.Install(Logger);
        SliderTable.Install(Logger);
        StartCoroutine(AverageBody.WriteOnce(Logger));
        ExportFolderName.Install(Logger);
        _hotkey = Config.Bind("Poses", "Hotkey", new KeyboardShortcut(KeyCode.F9, KeyCode.LeftControl, KeyCode.LeftShift),
            "Exports every pose of UserData/Studio/pose for Blender's library.");
        _previews = Config.Bind("Poses", "Previews", true, "Renders a thumbnail of every pose for Blender's Asset Browser.");
        _previewSize = Config.Bind("Poses", "Preview size", 256, "Size in pixels of the thumbnails.");
        BindFaces();
    }

    void Update()
    {
        BustPhysicsExport.SampleFrame(Time.deltaTime);
        WatchJob();
        if (_hotkey.Value.IsDown()) Run();
        else if (_faceHotkey.Value.IsDown()) RunFaces();
    }

    void Run()
    {
        if (_running) { Show("KKBP Poses: already exporting, wait until it finishes.", 3); return; }
        StartCoroutine(Export());
    }

    void Show(string text, float seconds) { Show(text, seconds, Color.white); }

    void Show(string text, float seconds, Color color)
    {
        _status = text;
        _statusColor = color;
        _statusUntil = Time.realtimeSinceStartup + seconds;
        Logger.LogInfo(text);
    }

    void OnGUI()
    {
        DrawFaceButton();
        if (string.IsNullOrEmpty(_status) || (!_running && Time.realtimeSinceStartup > _statusUntil)) return;
        var style = new GUIStyle(GUI.skin.box) { fontSize = 18, alignment = TextAnchor.MiddleCenter, wordWrap = true };
        style.normal.textColor = _statusColor;
        GUI.Box(new Rect(Screen.width / 2f - 360, 40, 720, 90), _status, style);
    }

    static Studio.OCIChar FindCharacter()
    {
        var studio = Studio.Studio.Instance;
        if (studio == null) return null;
        foreach (var node in studio.treeNodeCtrl.selectNodes ?? new Studio.TreeNodeObject[0])
        {
            var chara = Studio.Studio.GetCtrlInfo(node) as Studio.OCIChar;
            if (chara != null) return chara;
        }
        return studio.dicObjectCtrl.Values.OfType<Studio.OCIChar>().FirstOrDefault();
    }

    static string F(float v) { return v.ToString("R", CultureInfo.InvariantCulture); }

    static string Json(string s)
    {
        var sb = new StringBuilder("\"");
        foreach (char c in s)
        {
            if (c == '"' || c == '\\') sb.Append('\\').Append(c);
            else if (c < ' ') sb.Append("\\u").Append(((int)c).ToString("x4"));
            else sb.Append(c);
        }
        return sb.Append('"').ToString();
    }

    static string Vec(Vector3 v) { return "[" + F(v.x) + "," + F(v.y) + "," + F(v.z) + "]"; }
    static string Quat(Quaternion q) { return "[" + F(q.x) + "," + F(q.y) + "," + F(q.z) + "," + F(q.w) + "]"; }

    static readonly Color32 Background = new Color32(56, 56, 61, 255);
    Camera _shotCamera;
    Renderer[] _others = new Renderer[0];

    // Off-screen camera for the thumbnails (no image effects, so the background stays flat) and the
    // renderers of everything else that shares the character's layers (other characters, items),
    // which are hidden only while each thumbnail renders.
    void BeginShots(ChaControl cha)
    {
        var main = Camera.main;
        var go = new GameObject("KKBP preview camera");
        go.hideFlags = HideFlags.HideAndDontSave;
        _shotCamera = go.AddComponent<Camera>();
        if (main != null) _shotCamera.CopyFrom(main);
        _shotCamera.enabled = false;
        var own = new HashSet<Renderer>(cha.GetComponentsInChildren<Renderer>(true));
        int mask = 0;
        foreach (var r in own) mask |= 1 << r.gameObject.layer;
        _others = FindObjectsOfType<Renderer>().Where(r => !own.Contains(r) && (mask & (1 << r.gameObject.layer)) != 0).ToArray();
    }

    void EndShots()
    {
        if (_shotCamera != null) Destroy(_shotCamera.gameObject);
        _shotCamera = null;
        _others = new Renderer[0];
    }

    // Renders only the character from a 3/4 front view, then crops the image to the character's
    // silhouette so every thumbnail is filled whatever the pose. The user's camera is put back at once.
    void RenderPreview(ChaControl cha, Transform[] bones, Transform head, string path)
    {
        var main = Camera.main;
        var cam = _shotCamera;
        if (main == null || cam == null) throw new InvalidOperationException("no camera");

        var b = new Bounds(bones[0].position, Vector3.zero);
        foreach (var t in bones) b.Encapsulate(t.position);
        float unit = Mathf.Max(b.size.magnitude, 0.1f);
        if (head != null) b.Encapsulate(head.position + head.up * unit * 0.2f);
        b.Expand(unit * 0.3f);

        int mask = 0;
        foreach (var r in cha.GetComponentsInChildren<Renderer>(false)) mask |= 1 << r.gameObject.layer;

        Vector3 fwd = cha.transform.forward;
        fwd.y = 0f;
        if (fwd.sqrMagnitude < 1e-6f) fwd = Vector3.forward;
        Vector3 dir = (Quaternion.AngleAxis(25f, Vector3.up) * fwd.normalized + Vector3.up * 0.25f).normalized;
        const float fov = 30f;
        float dist = b.extents.magnitude / Mathf.Sin(fov * 0.5f * Mathf.Deg2Rad);

        int size = Mathf.Clamp(_previewSize.Value, 64, 1024);
        int big = Mathf.Min(size * 3, 2048);
        Vector3 savedPos = main.transform.position;
        Quaternion savedRot = main.transform.rotation;
        var hidden = new List<Renderer>();
        var rt = RenderTexture.GetTemporary(big, big, 24, RenderTextureFormat.ARGB32);
        var prevActive = RenderTexture.active;
        Texture2D tex = null, outTex = null;
        try
        {
            // The Studio light follows the main camera, so it moves with the shot as before.
            main.transform.position = b.center + dir * dist;
            main.transform.rotation = Quaternion.LookRotation(-dir, Vector3.up);
            cam.transform.position = main.transform.position;
            cam.transform.rotation = main.transform.rotation;
            cam.fieldOfView = fov;
            cam.aspect = 1f;
            cam.nearClipPlane = 0.02f;
            cam.farClipPlane = Mathf.Max(main.farClipPlane, dist * 4f);
            cam.cullingMask = mask;
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = Background;
            cam.targetTexture = rt;
            foreach (var r in _others) if (r != null && r.enabled) { r.enabled = false; hidden.Add(r); }
            cam.Render();
            foreach (var r in hidden) if (r != null) r.enabled = true;
            hidden.Clear();
            RenderTexture.active = rt;
            tex = new Texture2D(big, big, TextureFormat.RGB24, false);
            tex.ReadPixels(new Rect(0, 0, big, big), 0, 0);
            tex.Apply();
            outTex = Crop(tex.GetPixels32(), big, size);
            File.WriteAllBytes(path, outTex.EncodeToPNG());
        }
        finally
        {
            foreach (var r in hidden) if (r != null) r.enabled = true;
            cam.targetTexture = null;
            main.transform.position = savedPos;
            main.transform.rotation = savedRot;
            RenderTexture.active = prevActive;
            RenderTexture.ReleaseTemporary(rt);
            if (tex != null) Destroy(tex);
            if (outTex != null) Destroy(outTex);
        }
    }

    static bool IsBackground(Color32 c)
    {
        return Mathf.Abs(c.r - Background.r) + Mathf.Abs(c.g - Background.g) + Mathf.Abs(c.b - Background.b) <= 9;
    }

    // Square crop around everything that is not background, with a small margin, averaged down to size.
    static Texture2D Crop(Color32[] px, int big, int size)
    {
        int minX = big, minY = big, maxX = -1, maxY = -1;
        for (int y = 0; y < big; y++)
        {
            int row = y * big;
            for (int x = 0; x < big; x++)
            {
                if (IsBackground(px[row + x])) continue;
                if (x < minX) minX = x;
                if (x > maxX) maxX = x;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
            }
        }
        float cx = big * 0.5f, cy = big * 0.5f, side = big;
        if (maxX >= 0)
        {
            cx = (minX + maxX + 1) * 0.5f;
            cy = (minY + maxY + 1) * 0.5f;
            side = Mathf.Max(maxX - minX + 1, maxY - minY + 1) * 1.08f + 4f;
            side = Mathf.Min(side, big);
        }
        return Resample(px, big, size, cx - side * 0.5f, cy - side * 0.5f, side);
    }

    // Box-filtered square window [left, left+side) x [bottom, bottom+side) of the big image, at size x size.
    static Texture2D Resample(Color32[] px, int big, int size, float left, float bottom, float side)
    {
        float step = side / size;
        int n = Mathf.Clamp(Mathf.CeilToInt(step), 1, 8);
        var result = new Color32[size * size];
        for (int oy = 0; oy < size; oy++)
            for (int ox = 0; ox < size; ox++)
            {
                int r = 0, g = 0, bl = 0;
                for (int j = 0; j < n; j++)
                    for (int i = 0; i < n; i++)
                    {
                        int sx = Mathf.FloorToInt(left + (ox + (i + 0.5f) / n) * step);
                        int sy = Mathf.FloorToInt(bottom + (oy + (j + 0.5f) / n) * step);
                        Color32 c = sx >= 0 && sy >= 0 && sx < big && sy < big ? px[sy * big + sx] : Background;
                        r += c.r; g += c.g; bl += c.b;
                    }
                int count = n * n;
                result[oy * size + ox] = new Color32((byte)(r / count), (byte)(g / count), (byte)(bl / count), 255);
            }
        var outTex = new Texture2D(size, size, TextureFormat.RGB24, false);
        outTex.SetPixels32(result);
        outTex.Apply();
        return outTex;
    }

    IEnumerator Export()
    {
        var chara = FindCharacter();
        if (chara == null) { Show("KKBP Poses: select a character in the Workspace.", 6, new Color(1f, 0.45f, 0.45f)); yield break; }
        string root = Path.Combine(Paths.GameRootPath, "UserData/Studio/pose");
        if (!Directory.Exists(root)) { Show("KKBP Poses: there is no folder " + root, 6, new Color(1f, 0.45f, 0.45f)); yield break; }
        var files = Directory.GetFiles(root, "*.dat", SearchOption.AllDirectories);
        if (_poseFolders != null)
            files = files.Where(f => _poseFolders.Contains((Path.GetDirectoryName(f) ?? "").Substring(root.Length).Replace('\\', '/').Trim('/'))).ToArray();
        if (_poseJob && _poseFiles != null)
            files = files.Where(f => _poseFiles.Contains(f.Substring(root.Length).TrimStart('/', '\\').Replace('\\', '/'))).ToArray();
        Array.Sort(files, StringComparer.OrdinalIgnoreCase);
        if (files.Length == 0) { Show("KKBP Poses: there are no poses in UserData/Studio/pose.", 6, new Color(1f, 0.45f, 0.45f)); yield break; }

        var cha = chara.charInfo;
        var all = cha.objBodyBone != null ? cha.objBodyBone.GetComponentsInChildren<Transform>(true)
                                          : cha.GetComponentsInChildren<Transform>(true);
        var lookup = new Dictionary<string, Transform>();
        foreach (var t in all) if (!lookup.ContainsKey(t.name)) lookup[t.name] = t;
        Transform height, waist;
        if (!lookup.TryGetValue("cf_n_height", out height) || !lookup.TryGetValue(WaistBone, out waist))
        {
            Show("KKBP Poses: the character does not have cf_n_height or " + WaistBone + ".", 6, new Color(1f, 0.45f, 0.45f));
            yield break;
        }
        var bones = BoneNames.Where(lookup.ContainsKey).Select(n => lookup[n]).ToArray();

        // Rest position of the waist joint in the unscaled model space, from the skin's bind pose.
        Vector3 restWaist = Vector3.zero;
        bool haveRest = false;
        foreach (var smr in cha.GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            if (smr.sharedMesh == null) continue;
            int index = Array.IndexOf(smr.bones, waist);
            if (index < 0 || index >= smr.sharedMesh.bindposes.Length) continue;
            restWaist = smr.sharedMesh.bindposes[index].inverse.GetColumn(3);
            haveRest = true;
            break;
        }

        string folder = _poseJob ? JobPath("poses") : Path.Combine(Paths.GameRootPath, "UserData/Studio/KKBP_Poses");    // a job never replaces the user's own export
        string previewFolder = Path.Combine(folder, "previews");
        Directory.CreateDirectory(previewFolder);
        foreach (var old in Directory.GetFiles(previewFolder, "*.png")) File.Delete(old);

        Transform headBone;
        lookup.TryGetValue("cf_j_head", out headBone);
        // Off screen, Unity skips the animator and the skinning; the poses must be fully solved.
        var animators = cha.GetComponentsInChildren<Animator>(true);
        var cullModes = animators.Select(a => a.cullingMode).ToArray();
        var skins = cha.GetComponentsInChildren<SkinnedMeshRenderer>(true);
        var offscreen = skins.Select(r => r.updateWhenOffscreen).ToArray();
        foreach (var a in animators) a.cullingMode = AnimatorCullingMode.AlwaysAnimate;
        foreach (var r in skins) r.updateWhenOffscreen = true;

        _running = true;
        BeginShots(cha);
        var original = new Studio.PauseCtrl.FileInfo(chara);
        var sb = new StringBuilder();
        sb.Append("{\"format\":\"KKBPStudioPoses\",\"version\":1,\"character\":")
          .Append(Json(cha.fileParam.fullname)).Append(",\"space\":\"cf_n_height, Unity left handed Y up; quaternion XYZW\"")
          .Append(",\"rest_waist\":").Append(haveRest ? Vec(restWaist) : "null")
          .Append(",\"poses\":[");
        int done = 0, failed = 0, previews = 0;
        float started = Time.realtimeSinceStartup;
        var failures = new List<string>();
        try
        {
            for (int i = 0; i < files.Length; i++)
            {
                string rel = files[i].Substring(root.Length).TrimStart('/', '\\').Replace('\\', '/');
                Show("KKBP Poses: " + (i + 1) + " / " + files.Length + "\n" + rel, 2);
                if (_poseJob)
                {
                    if (Cancelled) break;
                    State("poses", i + 1, files.Length, rel);
                }
                string name = null;
                bool ok;
                try
                {
                    name = Studio.PauseCtrl.LoadName(files[i]);
                    ok = Studio.PauseCtrl.Load(chara, files[i]);
                }
                catch (Exception e)
                {
                    ok = false;
                    Logger.LogWarning(rel + ": " + e.Message);
                }
                if (!ok) { failed++; failures.Add(rel); continue; }
                // Let the base animation, FK and IK settle, then read after LateUpdate.
                yield return null;
                yield return null;
                yield return new WaitForEndOfFrame();

                var inv = Quaternion.Inverse(height.rotation);
                if (done > 0) sb.Append(',');
                sb.Append("\n{\"file\":").Append(Json(rel)).Append(",\"name\":").Append(Json(name ?? Path.GetFileNameWithoutExtension(rel)))
                  .Append(",\"waist\":").Append(Vec(height.InverseTransformPoint(waist.position)))
                  .Append(",\"bones\":{");
                for (int b = 0; b < bones.Length; b++)
                {
                    if (b > 0) sb.Append(',');
                    sb.Append(Json(bones[b].name)).Append(':').Append(Quat(inv * bones[b].rotation));
                }
                sb.Append('}');
                string preview = null;
                if (_previews.Value)
                {
                    try
                    {
                        preview = "previews/" + done.ToString("0000") + ".png";
                        RenderPreview(cha, bones, headBone, Path.Combine(folder, preview));
                        previews++;
                    }
                    catch (Exception e)
                    {
                        preview = null;
                        Logger.LogWarning("Preview " + rel + ": " + e.Message);
                    }
                }
                sb.Append(",\"preview\":").Append(preview == null ? "null" : Json(preview)).Append('}');
                done++;
            }
        }
        finally
        {
            original.Apply(chara);
            for (int a = 0; a < animators.Length; a++) if (animators[a] != null) animators[a].cullingMode = cullModes[a];
            for (int r = 0; r < skins.Length; r++) if (skins[r] != null) skins[r].updateWhenOffscreen = offscreen[r];
            EndShots();
            _running = false;
        }
        sb.Append("\n],\"failed\":[").Append(string.Join(",", failures.Select(Json).ToArray())).Append("]}\n");

        string output = Path.Combine(folder, "poses.kkposes.json");
        File.WriteAllText(output, sb.ToString(), new UTF8Encoding(false));
        int seconds = Mathf.RoundToInt(Time.realtimeSinceStartup - started);
        string time = seconds >= 60 ? (seconds / 60) + " min " + (seconds % 60) + " s" : seconds + " s";
        bool clean = failed == 0 && (!_previews.Value || previews == done);
        Show((clean ? "Done, everything went well: " : "Finished with warnings: ") + done + " poses in " + time +
             (_previews.Value ? " · " + previews + " thumbnails" : "") +
             (failed > 0 ? " · " + failed + " poses could not be read" : "") +
             "\nNow in Blender: KKBP panel → Pose library", 20,
             clean ? new Color(0.55f, 1f, 0.55f) : new Color(1f, 0.85f, 0.4f));
    }
}
