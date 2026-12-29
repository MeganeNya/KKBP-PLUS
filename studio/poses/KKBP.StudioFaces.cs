// KKBP Studio Faces: applies every expression saved in the ExpressionControl panel (L key) to the
// selected character, records the face blend shapes and the iris the game ends up with and renders
// a close-up of the head, for Blender's face library ("Face library"). The character's face
// is restored at the end. The faces are applied by the panel's own code, so what is exported is what
// the panel shows, including what KKBP Full Faces adds: KKPE's sliders, brow opening and gaze.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Xml;
using BepInEx;
using BepInEx.Configuration;
using UnityEngine;

public sealed partial class StudioPoses
{
    // Renderers whose blend shapes make the expression (eyes, mouth, brows and their lines).
    static readonly string[] FaceRenderers = { "cf_O_face", "cf_O_mayuge", "cf_O_eyeline", "cf_O_eyeline_low",
        "cf_O_noseline", "cf_O_tooth", "cf_O_canine", "o_tang", "cf_Ohitomi_L", "cf_Ohitomi_R" };
    static readonly string[] IrisRenderers = { "cf_Ohitomi_L02", "cf_Ohitomi_R02" };

    ConfigEntry<KeyboardShortcut> _faceHotkey;
    ConfigEntry<int> _facePreviewSize;
    ConfigEntry<bool> _faceButton;
    ConfigEntry<string> _faceFilter;

    void BindFaces()
    {
        _faceHotkey = Config.Bind("Faces", "Hotkey", new KeyboardShortcut(KeyCode.F11, KeyCode.LeftControl, KeyCode.LeftShift),
            "Exports every face of ExpressionControl for Blender's face library.");
        _facePreviewSize = Config.Bind("Faces", "Preview size", 256, "Size in pixels of the face thumbnails.");
        _faceButton = Config.Bind("Faces", "Show button", true,
            "Shows the «Export faces» button at the top right when there is a character in the scene.");
        _faceFilter = Config.Bind("Faces", "Only names", "",
            "Exports only the faces whose name matches this regular expression, for example ^(Happy|Sad). Empty: all of them.");
    }

    // ---------------- ExpressionControl's panel, by reflection ----------------

    const BindingFlags Any = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;

    static object Get(object o, string name)
    {
        var f = o.GetType().GetField(name, Any);
        if (f == null) throw new MissingMemberException("ExpressionControl." + name);
        return f.GetValue(o);
    }

    static object Invoke(object o, string name, params object[] args)
    {
        var m = o.GetType().GetMethod(name, Any);
        if (m == null) throw new MissingMemberException("ExpressionControl." + name);
        return m.Invoke(o, args);
    }

    // The panel's own record of the character. Its list is refreshed only when L is pressed.
    static object PanelCharacter(MonoBehaviour panel, Studio.OCIChar chara)
    {
        Invoke(panel, "UpdateFemale");
        foreach (var data in (IList)Get(panel, "femaleList"))
            if (ReferenceEquals(Get(data, "ociFemale"), chara)) return data;
        throw new InvalidOperationException("the panel does not see the character");
    }

    // The panel keeps a coroutine per attribute (coEyeOpenSlide, coEyeSmallSlide...) while it slides to its value.
    static bool Sliding(object panel)
    {
        foreach (var f in panel.GetType().GetFields(Any))
            if (f.Name.StartsWith("co") && f.Name.EndsWith("Slide") && f.GetValue(panel) != null) return true;
        return false;
    }

    // Texture transform of each iris: what moves with the gaze and shrinks with the panel's "eyeSmall".
    static string Iris(ChaControl cha)
    {
        var parts = new List<string>();
        foreach (var name in IrisRenderers)
        {
            Vector4 i;
            if (IrisTransform(cha, name, out i))
                parts.Add(Json(name.Contains("_L") ? "L" : "R") + ":[" + F(i.x) + "," + F(i.y) + "," + F(i.z) + "," + F(i.w) + "]");
        }
        return "{" + string.Join(",", parts.ToArray()) + "}";
    }

    // offset x, offset y, scale x, scale y
    static bool IrisTransform(ChaControl cha, string name, out Vector4 iris)
    {
        iris = Vector4.zero;
        var r = cha.objHead.GetComponentsInChildren<Renderer>(true).FirstOrDefault(x => x.name == name);
        if (r == null || r.sharedMaterial == null || !r.sharedMaterial.HasProperty("_MainTex")) return false;
        Vector2 o = r.sharedMaterial.GetTextureOffset("_MainTex"), s = r.sharedMaterial.GetTextureScale("_MainTex");
        iris = new Vector4(o.x, o.y, s.x, s.y);
        return true;
    }

    // Did the panel's slides leave the pupil as the face asks? The gaze moves it but never changes its size.
    // Comic eyes hide the real ones, whose pupils then keep moving on their own.
    static bool IrisArrived(ChaControl cha, IEnumerable<SkinnedMeshRenderer> renderers, Vector4 rest, FacePreset p)
    {
        foreach (var r in renderers)
            for (int k = 0; k < r.sharedMesh.blendShapeCount; k++)
                if (r.GetBlendShapeWeight(k) > 50f && r.sharedMesh.GetBlendShapeName(k).EndsWith("_gag")) return true;
        Vector4 now;
        if (!IrisTransform(cha, IrisRenderers[0], out now)) return true;
        if (Mathf.Abs(now.z - rest.z - p.EyeSmall) > 0.01f) return false;
        return p.EyeY < 0.01f || Mathf.Abs(now.y - rest.y + p.EyeSmall / 2f) > 0.005f;
    }

    // On-screen button, top right (Studio has no panels there). Shown only with a character in the scene.
    void DrawFaceButton()
    {
        if (!_faceButton.Value) return;
        var studio = Studio.Studio.Instance;
        if (studio == null || !studio.dicObjectCtrl.Values.OfType<Studio.OCIChar>().Any()) return;
        var rect = new Rect(Screen.width - 200, 12, 188, 36);
        var style = new GUIStyle(GUI.skin.button) { fontSize = 16 };
        bool was = GUI.enabled;
        GUI.enabled = !_running;
        if (GUI.Button(rect, _running ? "Exporting…" : "Export faces", style)) RunFaces();
        GUI.enabled = was;
    }

    void RunFaces()
    {
        if (_running) { Show("KKBP: already exporting, wait until it finishes.", 3); return; }
        StartCoroutine(ExportFaces());
    }

    sealed class FacePreset
    {
        public string Guid, Name;
        public int Brow, Eyes, Mouth;
        public float EyeOpen = 1f, MouthOpen, Blush, EyeY, EyeSmall;
        public int Tears;
        public bool HideHighlight;
    }

    static float Attr(XmlElement e, string name, float fallback)
    {
        float v;
        return float.TryParse(e.GetAttribute(name), NumberStyles.Float, CultureInfo.InvariantCulture, out v) ? v : fallback;
    }

    static List<FacePreset> ReadPresets(string path)
    {
        var doc = new XmlDocument();
        doc.Load(path);
        var list = new List<FacePreset>();
        foreach (XmlNode node in doc.SelectNodes("/root/Expressions/item"))
        {
            var e = node as XmlElement;
            if (e == null) continue;
            list.Add(new FacePreset
            {
                Guid = e.GetAttribute("guid"),
                Name = e.GetAttribute("name"),
                Brow = (int)Attr(e, "eyebrowPtn", 0),
                Eyes = (int)Attr(e, "eyesPtn", 0),
                Mouth = (int)Attr(e, "mouthPtn", 0),
                EyeOpen = Attr(e, "eyeOpen", 1f),
                MouthOpen = Attr(e, "mouthOpen", 0f),
                Blush = Attr(e, "hohoAka", 0f),
                Tears = (int)Attr(e, "tearLv", 0),
                EyeY = Attr(e, "eyeY", 0f),
                EyeSmall = Attr(e, "eyeSmall", 0f),
                HideHighlight = e.GetAttribute("hideHighlight") == "true",
            });
        }
        return list;
    }

    static void ApplyFace(Studio.OCIChar oc, int brow, int eyes, int mouth, float eyeOpen, float mouthOpen,
                          bool blink, float blush, int tears, bool hideHighlight)
    {
        var cha = oc.charInfo;
        cha.ChangeEyebrowPtn(brow, false);
        cha.ChangeEyesPtn(eyes, false);
        cha.ChangeMouthPtn(mouth, false);
        oc.ChangeBlink(blink);
        oc.ChangeEyesOpen(eyeOpen);
        oc.ChangeMouthOpen(mouthOpen);
        oc.SetHohoAkaRate(blush);
        oc.SetTearsLv((byte)Mathf.Clamp(tears, 0, 3));
        cha.HideEyeHighlight(hideHighlight);
    }

    // Close-up of the head from slightly to the side, framed on the eyes and mouth, so the
    // expression fills the thumbnail. The user's camera is put back at once.
    void RenderFace(ChaControl cha, Transform head, string path)
    {
        var main = Camera.main;
        var cam = _shotCamera;
        if (main == null || cam == null) throw new InvalidOperationException("no camera");

        // Head-local points measured on KK heads: eyes at (±0.054, 0.089, 0.070), mouth at (0, 0.019, 0.100).
        Vector3 center = head.TransformPoint(new Vector3(0f, 0.066f, 0.075f));
        float radius = Vector3.Distance(head.TransformPoint(new Vector3(-0.054f, 0.089f, 0.07f)),
                                        head.TransformPoint(new Vector3(0.054f, 0.089f, 0.07f))) * 1.05f;
        radius = Mathf.Max(radius, 0.02f);
        Vector3 dir = (Quaternion.AngleAxis(9f, head.up) * head.forward + head.up * 0.08f).normalized;
        const float fov = 25f;
        float dist = radius / Mathf.Sin(fov * 0.5f * Mathf.Deg2Rad);

        int mask = 0;
        foreach (var r in cha.GetComponentsInChildren<Renderer>(false)) mask |= 1 << r.gameObject.layer;

        int size = Mathf.Clamp(_facePreviewSize.Value, 64, 1024);
        int big = Mathf.Min(size * 3, 2048);
        Vector3 savedPos = main.transform.position;
        Quaternion savedRot = main.transform.rotation;
        var hidden = new List<Renderer>();
        var rt = RenderTexture.GetTemporary(big, big, 24, RenderTextureFormat.ARGB32);
        var prevActive = RenderTexture.active;
        Texture2D tex = null, outTex = null;
        try
        {
            main.transform.position = center + dir * dist;
            main.transform.rotation = Quaternion.LookRotation(-dir, head.up);
            cam.transform.position = main.transform.position;
            cam.transform.rotation = main.transform.rotation;
            cam.fieldOfView = fov;
            cam.aspect = 1f;
            cam.nearClipPlane = Mathf.Max(0.005f, dist * 0.1f);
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
            outTex = Resample(tex.GetPixels32(), big, size, 0f, 0f, big);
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

    IEnumerator ExportFaces()
    {
        Color red = new Color(1f, 0.45f, 0.45f);
        var chara = FindCharacter();
        if (chara == null) { Show("KKBP Faces: select a character in the Workspace.", 6, red); yield break; }
        string xml = Path.Combine(Paths.PluginPath, "ExpressionControl.xml");
        if (!File.Exists(xml)) { Show("KKBP Faces: does not exist: " + xml + "\nIs ExpressionControl installed?", 8, red); yield break; }
        List<FacePreset> presets;
        try { presets = ReadPresets(xml); }
        catch (Exception e) { Show("KKBP Faces: ExpressionControl.xml could not be read: " + e.Message, 8, red); yield break; }
        if (_faceFilter.Value.Trim().Length > 0)
        {
            try { presets = presets.Where(p => System.Text.RegularExpressions.Regex.IsMatch(p.Name, _faceFilter.Value.Trim())).ToList(); }
            catch (ArgumentException e) { Show("KKBP Faces: the «Only names» filter is not valid: " + e.Message, 8, red); yield break; }
        }
        if (presets.Count == 0) { Show("KKBP Faces: ExpressionControl.xml has no saved faces (or the «Only names» filter leaves them all out).", 6, red); yield break; }

        var cha = chara.charInfo;
        Transform head = null;
        foreach (var t in cha.objBodyBone.GetComponentsInChildren<Transform>(true))
            if (t.name == "cf_j_head") { head = t; break; }
        if (head == null) { Show("KKBP Faces: the character has no cf_j_head.", 6, red); yield break; }
        var renderers = cha.GetComponentsInChildren<SkinnedMeshRenderer>(true)
            .Where(r => r.sharedMesh != null && r.sharedMesh.blendShapeCount > 0 && FaceRenderers.Contains(r.name)).ToArray();
        if (!renderers.Any(r => r.name == "cf_O_face")) { Show("KKBP Faces: the face was not found (cf_O_face).", 6, red); yield break; }

        string folder = Path.Combine(Paths.GameRootPath, "UserData/Studio/KKBP_Caras");
        string previewFolder = Path.Combine(folder, "previews");
        Directory.CreateDirectory(previewFolder);
        foreach (var old in Directory.GetFiles(previewFolder, "*.png")) File.Delete(old);

        // The panel applies the faces. Without it (another version), only the patterns can be applied.
        object panel = null;
        var saved = new Dictionary<string, object>();
        var control = FindObjectsOfType<MonoBehaviour>()
            .FirstOrDefault(m => m != null && m.enabled && m.GetType().FullName == "ExpressionControl.ExpressionControl");
        string panelProblem = control == null ? "ExpressionControl is not active" : null;
        if (control != null)
        {
            try
            {
                panel = PanelCharacter(control, chara);
                foreach (var e in (IList)Get(Get(control, "xml"), "expressions")) saved[(string)Get(e, "guid")] = e;
            }
            catch (Exception e) { panel = null; panelProblem = e.Message; }
        }
        if (panelProblem != null) Logger.LogWarning("Faces without sliders, eyebrows or gaze: " + panelProblem);

        var st = cha.fileStatus;
        int oBrow = st.eyebrowPtn, oEyes = st.eyesPtn, oMouth = st.mouthPtn, oTears = st.tearsLv;
        float oEyeOpen = st.eyesOpenMax, oMouthOpen = st.mouthOpenMax, oBlush = st.hohoAkaRate;
        bool oBlink = st.eyesBlink, oHide = st.hideEyesHighlight;
        int oLook = st.eyesLookPtn;
        float oBrowOpen = cha.GetEyebrowOpenMax(), oOpenStudio = chara.oiCharInfo.mouthOpen;
        var skins = cha.GetComponentsInChildren<SkinnedMeshRenderer>(true);
        var offscreen = skins.Select(r => r.updateWhenOffscreen).ToArray();
        foreach (var r in skins) r.updateWhenOffscreen = true;

        _running = true;
        BeginShots(cha);
        chara.ChangeLookEyesPtn(0, false);      // straight ahead; a face with its own gaze changes it
        cha.ChangeEyebrowOpenMax(1f);
        ApplyFace(chara, 0, 0, 0, 1f, 0f, false, 0f, 0, false);
        for (float t0 = Time.realtimeSinceStartup; Time.realtimeSinceStartup - t0 < 0.5f;) yield return null;
        yield return new WaitForEndOfFrame();
        var sb = new StringBuilder();
        sb.Append("{\"format\":\"KKBPStudioFaces\",\"version\":2,\"irisRest\":").Append(Iris(cha)).Append(",\"complete\":")
          .Append(panel != null ? "true" : "false").Append(",\"character\":").Append(Json(cha.fileParam.fullname))
          .Append(",\"source\":\"ExpressionControl.xml\",\"weights\":\"blend shape weight / 100\",\"faces\":[");
        int done = 0, previews = 0;
        var late = new List<string>();
        Vector4 irisRest;
        IrisTransform(cha, IrisRenderers[0], out irisRest);
        float started = Time.realtimeSinceStartup;
        try
        {
            for (int i = 0; i < presets.Count; i++)
            {
                var p = presets[i];
                Show("KKBP Faces: " + (i + 1) + " / " + presets.Count + "\n" + p.Name, 2);
                object expression = null;
                bool own = panel != null && saved.TryGetValue(p.Guid, out expression);
                // Once in a while a slide of the panel ends without moving the pupil: put the face again.
                for (int attempt = 0; attempt < 4; attempt++)
                {
                    if (own)
                    {
                        Invoke(panel, "SetExpression", expression);
                        chara.ChangeBlink(false);
                    }
                    else ApplyFace(chara, p.Brow, p.Eyes, p.Mouth, p.EyeOpen, p.MouthOpen, false, p.Blush, p.Tears, p.HideHighlight);
                    // The face blends toward its new pattern and opening over a few frames, and the panel
                    // slides opening, blush and pupils for longer when they change a lot.
                    float t0 = Time.realtimeSinceStartup;
                    while (Time.realtimeSinceStartup - t0 < 0.45f) yield return null;
                    while (panel != null && Sliding(panel) && Time.realtimeSinceStartup - t0 < 4f) yield return null;
                    for (float t1 = Time.realtimeSinceStartup; Time.realtimeSinceStartup - t1 < 0.1f;) yield return null;
                    yield return new WaitForEndOfFrame();
                    if (!own || IrisArrived(cha, renderers, irisRest, p)) break;
                    Logger.LogInfo("KKBP Faces: the pupil of «" + p.Name + "» did not reach its place (" + Iris(cha) + "), attempt " + (attempt + 1));
                    if (attempt == 3) late.Add(p.Name);
                }

                if (done > 0) sb.Append(',');
                sb.Append("\n{\"guid\":").Append(Json(p.Guid)).Append(",\"name\":").Append(Json(p.Name))
                  .Append(",\"eyebrowPtn\":").Append(p.Brow).Append(",\"eyesPtn\":").Append(p.Eyes).Append(",\"mouthPtn\":").Append(p.Mouth)
                  .Append(",\"eyeOpen\":").Append(F(p.EyeOpen)).Append(",\"mouthOpen\":").Append(F(p.MouthOpen))
                  .Append(",\"blush\":").Append(F(p.Blush)).Append(",\"tears\":").Append(cha.fileStatus.tearsLv)
                  .Append(",\"hideHighlight\":").Append(p.HideHighlight ? "true" : "false")
                  .Append(",\"eyeY\":").Append(F(p.EyeY)).Append(",\"eyeSmall\":").Append(F(p.EyeSmall))
                  .Append(",\"browOpen\":").Append(F(cha.GetEyebrowOpenMax())).Append(",\"iris\":").Append(Iris(cha))
                  .Append(",\"morphs\":{");
                bool first = true;
                var seen = new HashSet<string>();
                foreach (var r in renderers)
                {
                    var mesh = r.sharedMesh;
                    for (int k = 0; k < mesh.blendShapeCount; k++)
                    {
                        float w = r.GetBlendShapeWeight(k);
                        string name = mesh.GetBlendShapeName(k);
                        if (w <= 0.01f || !seen.Add(name)) continue;
                        if (!first) sb.Append(',');
                        first = false;
                        sb.Append(Json(name)).Append(':').Append(F(w / 100f));
                    }
                }
                sb.Append('}');
                string preview = null;
                try
                {
                    preview = "previews/" + done.ToString("0000") + ".png";
                    RenderFace(cha, head, Path.Combine(folder, preview));
                    previews++;
                }
                catch (Exception e)
                {
                    preview = null;
                    Logger.LogWarning("Thumbnail " + p.Name + ": " + e.Message);
                }
                sb.Append(",\"preview\":").Append(preview == null ? "null" : Json(preview)).Append('}');
                done++;
            }
        }
        finally
        {
            // A face without extras makes KKBP Caras completas take back the sliders of the last one.
            if (panel != null)
                try { Invoke(panel, "SetExpression", Activator.CreateInstance(Get(panel, "expression").GetType())); }
                catch (Exception e) { Logger.LogWarning("The panel did not release the last face: " + e.Message); }
            ApplyFace(chara, oBrow, oEyes, oMouth, oEyeOpen, oOpenStudio, oBlink, oBlush, oTears, oHide);
            cha.ChangeMouthOpenMax(oMouthOpen);
            cha.ChangeEyebrowOpenMax(oBrowOpen);
            chara.ChangeLookEyesPtn(oLook, false);
            for (int r = 0; r < skins.Length; r++) if (skins[r] != null) skins[r].updateWhenOffscreen = offscreen[r];
            EndShots();
            _running = false;
        }
        sb.Append("\n]}\n");

        File.WriteAllText(Path.Combine(folder, "caras.kkfaces.json"), sb.ToString(), new UTF8Encoding(false));
        int seconds = Mathf.RoundToInt(Time.realtimeSinceStartup - started);
        bool clean = previews == done && panel != null && late.Count == 0;
        Show((clean ? "Done, everything went well: " : "Finished with warnings: ") + done + " faces in " + seconds + " s · " +
             previews + " thumbnails" + (panel == null ? " (without the sliders or the gaze: " + panelProblem + ")" : "") +
             (late.Count > 0 ? "\nPupil badly measured in: " + string.Join(", ", late.ToArray()) : "") +
             "\nNow in Blender: KKBP panel → Create face library", 20,
             clean ? new Color(0.55f, 1f, 0.55f) : new Color(1f, 0.85f, 0.4f));
    }
}
