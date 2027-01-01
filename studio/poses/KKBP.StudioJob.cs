// Job mode: the KKBP Plus launcher leaves UserData/KKBP_Plus/job.json, and opens CharaStudio if it is not open. Studio
// then adds the character of the job, exports it for Blender (its rig is needed there), applies the static poses, records
// the animations the user ticked and leaves the scene empty. It stays open, for the next job. Without a job file nothing of
// this runs. In a CharaStudio that was already open, the job waits until the scene is empty: nothing of the user is lost.
//
//   job.json     what to do (launcher)            groups.json  the animations this game has (Studio)
//   go.json      the groups the user ticked       state.json   what Studio is doing, read by the launcher
//   cancel       if this file appears, it stops   animations/  the result: animations.json, *.bin, previews/
//
// The bone data of an animation is, frame by frame, the position of the waist (3 floats) and then the rotation of
// every bone of BoneNames relative to cf_n_height (4 signed shorts, 32767 = 1).
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using BepInEx;
using UnityEngine;

public sealed partial class StudioPoses
{
    [Serializable]
    sealed class Job
    {
        public string card = "";            // empty: no character, only the maps
        public bool poses = true, animations = true, translate = true, maps = false;
        public string poseFolders = "";     // inside UserData/Studio/pose, separated by |; empty = all
        public string poseFiles = "";       // the same with files: only these (the ones Blender does not have yet)
        public int fps = 30, maxSeconds = 60;
    }

    [Serializable]
    sealed class Go
    {
        public string groups = "";      // "group/category|group/category"
        public string only = "";        // "group/category/id|...": only these of the groups; empty = all
    }

    sealed class AnimeGroup
    {
        public int group, category;
        public string name;
        public List<KeyValuePair<int, Studio.Info.AnimeLoadInfo>> items;
        public string Key { get { return group + "/" + category; } }
    }

    static string JobFolder { get { return Path.Combine(Paths.GameRootPath, "UserData/KKBP_Plus"); } }
    static string JobPath(string name) { return Path.Combine(JobFolder, name); }

    HashSet<string> _poseFolders;       // folders inside UserData/Studio/pose to export ("" = the root); null = all of them
    HashSet<string> _poseFiles;         // the same with files
    float _stateWritten;

    bool _jobBusy;
    float _nextJobLook;

    void Start()
    {
        Application.runInBackground = true;     // the launcher is the window in front
        if (File.Exists(JobPath("job.json"))) TakeJob(true);
    }

    void WatchJob()
    {
        if (_jobBusy || _running || Time.unscaledTime < _nextJobLook) return;
        _nextJobLook = Time.unscaledTime + 1f;
        if (File.Exists(JobPath("job.json"))) TakeJob(false);
    }

    void TakeJob(bool opening)
    {
        _jobBusy = true;
        StartCoroutine(RunJob(opening));
    }

    static bool SceneIsEmpty
    {
        get { var studio = Singleton<Studio.Studio>.Instance; return studio.dicObjectCtrl.Count == 0 && studio.sceneInfo.map == -1; }
    }

    void State(string phase, int done, int total, string text)
    {
        bool now = done == 0 || done >= total;
        if (!now && Time.realtimeSinceStartup - _stateWritten < 0.4f) return;
        _stateWritten = Time.realtimeSinceStartup;
        try
        {
            string temp = JobPath("state.tmp"), file = JobPath("state.json");
            File.WriteAllText(temp, "{\"phase\":" + Json(phase) + ",\"done\":" + done + ",\"total\":" + total + ",\"text\":" + Json(text) + "}", new UTF8Encoding(false));
            if (File.Exists(file)) File.Delete(file);
            File.Move(temp, file);
        }
        catch (IOException) { }         // the launcher was reading it; the next one goes through
    }

    static bool Cancelled { get { return File.Exists(JobPath("cancel")); } }

    IEnumerator RunJob(bool opening)
    {
        Job job = null;
        string error = null;
        _jobError = null;
        try
        {
            job = JsonUtility.FromJson<Job>(File.ReadAllText(JobPath("job.json")));
            File.Delete(JobPath("job.json"));       // a crash must not start it again the next time
        }
        catch (Exception e) { error = "The job file could not be read: " + e.Message; }
        if (error != null) { State("error", 0, 0, error); _jobBusy = false; yield break; }

        State("starting", 0, 0, "CharaStudio is opening");
        while (Studio.Studio.Instance == null || Singleton<Studio.Info>.Instance == null || !Singleton<Studio.Info>.Instance.isLoadList) yield return null;
        yield return new WaitForSeconds(opening ? 2f : 0.2f);
        if (!opening && !SceneIsEmpty)
        {
            State("scene", 0, 0, "");
            while (!SceneIsEmpty && !Cancelled) yield return new WaitForSeconds(0.5f);
        }
        bool touched = !Cancelled;              // from here on, what is in the scene is of the job
        if (touched) yield return StartCoroutine(DoJob(job));
        _poseFolders = _poseFiles = null;       // the export by hand is of all of them again
        if (touched)
        {
            Singleton<Studio.Studio>.Instance.InitScene(false);
            for (int i = 0; i < 10; i++) yield return null;
        }
        _jobBusy = false;
        if (_jobError != null) State("error", 0, 0, _jobError);
        else State(Cancelled ? "cancelled" : "done", 1, 1, "");
    }

    string _jobError;

    IEnumerator DoJob(Job job)
    {
        string error = null;
        Studio.OCIChar chara = null;
        if (job.card.Length > 0)
        {
            State("character", 0, 0, "Adding the character");
            try
            {
                chara = job.card.Replace('\\', '/').ToLower().Contains("/male/") ? (Studio.OCIChar)Studio.AddObjectMale.Add(job.card) : Studio.AddObjectFemale.Add(job.card);
            }
            catch (Exception e) { error = "The character could not be loaded: " + e.Message; }
            if (error == null && chara == null) error = "The character could not be loaded: " + job.card;
            if (error != null) { _jobError = error; yield break; }
            for (int i = 0; i < 30; i++) yield return null;

            State("model", 0, 0, "Exporting the character for Blender");
            IEnumerator export = null;
            try { export = ModelExport(chara.charInfo); }
            catch (Exception e) { error = e.Message; }
            if (error != null) { _jobError = error; yield break; }
            yield return StartCoroutine(export);
        }

        if (job.poses && chara != null && !Cancelled)
        {
            _poseFolders = job.poseFolders.Length == 0 ? null : new HashSet<string>(job.poseFolders.Split('|'));
            _poseFiles = job.poseFiles.Length == 0 ? null : new HashSet<string>(job.poseFiles.Split('|'));
            State("poses", 0, 0, "Poses");
            _poseJob = true;
            yield return StartCoroutine(Export());
            _poseJob = false;
        }
        // Both lists are answered first, and then everything is recorded without anybody in front of it.
        List<AnimeGroup> groups = null;
        List<KeyValuePair<int, string>> maps = null;
        if (job.animations && chara != null && !Cancelled)
        {
            groups = AnimeGroups(job.translate);
            WriteGroups(groups, job.translate);
            State("choose", 0, 0, "Tick the animations in the launcher");
            yield return StartCoroutine(Answered("go.json"));
            if (!Cancelled)
            {
                var answer = JsonUtility.FromJson<Go>(File.ReadAllText(JobPath("go.json")));
                var ticked = new HashSet<string>(answer.groups.Split('|'));
                groups = groups.Where(g => ticked.Contains(g.Key)).ToList();
                if (answer.only.Length > 0)
                {
                    var only = new HashSet<string>(answer.only.Split('|'));
                    foreach (var g in groups) g.items = g.items.Where(i => only.Contains(g.Key + "/" + i.Key)).ToList();
                }
            }
        }
        if (job.maps && !Cancelled)
        {
            try { Type type; SceneryExport(out type); }
            catch (Exception e) { error = e.Message; }
            if (error != null) { _jobError = error; yield break; }
            maps = Maps(job.translate);
            WriteMaps(maps);
            State("choose maps", 0, 0, "Tick the maps in the launcher");
            _picturing = true;
            StartCoroutine(WriteMapPictures(maps));         // they arrive while the user looks at the list
            yield return StartCoroutine(Answered("go-maps.json"));
            while (_picturing) yield return null;
            if (!Cancelled)
            {
                var ticked = new HashSet<string>(JsonUtility.FromJson<GoMaps>(File.ReadAllText(JobPath("go-maps.json"))).maps.Split('|'));
                maps = maps.Where(m => ticked.Contains(m.Key.ToString())).ToList();
            }
        }
        if (groups != null && !Cancelled) yield return StartCoroutine(ExportAnimations(chara, groups.Where(g => g.items.Count > 0).ToList(), job));
        if (maps != null && maps.Count > 0 && !Cancelled) yield return StartCoroutine(ExportMaps(maps));
    }

    static IEnumerator Answered(string file)
    {
        while (!File.Exists(JobPath(file)) && !Cancelled) yield return new WaitForSeconds(0.5f);
        yield return new WaitForSeconds(0.2f);
    }

    // The export of KKBP Studio Export: Blender needs the rig of a character to put the poses on.
    static IEnumerator ModelExport(ChaControl cha)
    {
        BepInEx.PluginInfo info;
        if (!BepInEx.Bootstrap.Chainloader.PluginInfos.TryGetValue("codex.kkbp.studioexport", out info) || info.Instance == null)
            throw new InvalidOperationException("KKBP Studio Export is not installed.");
        var method = info.Instance.GetType().GetMethod("Export", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static);
        return (IEnumerator)method.Invoke(info.Instance, new object[] { cha });
    }

    static List<AnimeGroup> AnimeGroups(bool translate)
    {
        var info = Singleton<Studio.Info>.Instance;
        var result = new List<AnimeGroup>();
        foreach (var group in info.dicAnimeLoadInfo)
        {
            Studio.Info.GroupInfo names;
            info.dicAGroupCategory.TryGetValue(group.Key, out names);
            // Neither are the ones of the AnimationLoader mod ("AL F ...", "AL M ..."): adult scenes too, cut in thousands of pieces.
            if (names != null && names.name != null && (names.name.StartsWith("AL F ") || names.name.StartsWith("AL M "))) continue;
            foreach (var category in group.Value)
            {
                // The ones of the adult scenes of the game are of another class and are left out.
                var items = category.Value.Where(i => i.Value != null && !(i.Value is Studio.Info.HAnimeLoadInfo)).OrderBy(i => i.Key).ToList();
                if (items.Count == 0) continue;
                string name = null;
                if (names != null) names.dicCategory.TryGetValue(category.Key, out name);
                result.Add(new AnimeGroup { group = group.Key, category = category.Key, items = items,
                    name = Translated(names == null ? "Group " + group.Key : names.name, translate) + "/" + Translated(name ?? "Category " + category.Key, translate) });
            }
        }
        return result.OrderBy(g => g.group).ThenBy(g => g.category).ToList();
    }

    static MethodInfo _translate;
    static object _translator;

    // The names of the game are Japanese. If XUnity AutoTranslator has them translated, that name is used.
    static string Translated(string text, bool wanted)
    {
        if (!wanted || string.IsNullOrEmpty(text)) return text;
        try
        {
            if (_translate == null)
            {
                var type = Type.GetType("XUnity.AutoTranslator.Plugin.Core.AutoTranslator, XUnity.AutoTranslator.Plugin.Core");
                if (type == null) return text;
                _translator = type.GetProperty("Default", BindingFlags.Public | BindingFlags.Static).GetValue(null, null);
                _translate = _translator.GetType().GetInterfaces().SelectMany(i => i.GetMethods()).First(m => m.Name == "TryTranslate" && m.GetParameters().Length == 2);
            }
            var arguments = new object[] { text, null };
            return (bool)_translate.Invoke(_translator, arguments) && !string.IsNullOrEmpty(arguments[1] as string) ? ((string)arguments[1]).Trim() : text;
        }
        catch (Exception) { return text; }
    }

    void WriteGroups(List<AnimeGroup> groups, bool translate)
    {
        var lines = groups.Select(g => "{\"key\":" + Json(g.Key) + ",\"name\":" + Json(g.name) + ",\"items\":[" + string.Join(",",
            g.items.Select(i => "[" + i.Key + "," + Json(Translated(i.Value.name, translate)) + "," + Json(i.Value.name) + "]").ToArray()) + "]}").ToArray();
        File.WriteAllText(JobPath("groups.json"), "[" + string.Join(",\n", lines) + "]", new UTF8Encoding(false));
    }

    IEnumerator ExportAnimations(Studio.OCIChar chara, List<AnimeGroup> groups, Job job)
    {
        var cha = chara.charInfo;
        var lookup = new Dictionary<string, Transform>();
        foreach (var t in cha.objBodyBone.GetComponentsInChildren<Transform>(true)) if (!lookup.ContainsKey(t.name)) lookup[t.name] = t;
        Transform height = lookup["cf_n_height"], waist = lookup[WaistBone], head;
        lookup.TryGetValue("cf_j_head", out head);
        var names = BoneNames.Where(lookup.ContainsKey).ToArray();
        var bones = names.Select(n => lookup[n]).ToArray();
        string folder = JobPath("animations"), previews = Path.Combine(folder, "previews");
        Directory.CreateDirectory(previews);
        var animator = cha.animBody;
        var skins = cha.GetComponentsInChildren<SkinnedMeshRenderer>(true);
        animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
        foreach (var r in skins) r.updateWhenOffscreen = true;

        var json = new StringBuilder("{\"format\":\"KKBPStudioAnimations\",\"version\":1,\"fps\":" + job.fps + ",\"rest_waist\":" + RestWaist(cha, waist) + ",\"bones\":[" + string.Join(",", names.Select(Json).ToArray()) + "],\"animations\":[");
        int total = groups.Sum(g => g.items.Count), count = 0, saved = 0;
        var failures = new List<string>();
        _running = true;
        BeginShots(cha);
        try
        {
            foreach (var g in groups)
            {
                string binary = g.group + "_" + g.category + ".bin";
                using (var stream = new BinaryWriter(File.Create(Path.Combine(folder, binary))))
                    foreach (var item in g.items)
                    {
                        if (Cancelled) yield break;
                        string name = Translated(item.Value.name, job.translate);
                        Show("KKBP Plus: " + (++count) + " / " + total + "\n" + g.name + " · " + name, 2);
                        State("animations", count, total, g.name + " · " + name);
                        bool ok = true;
                        try { chara.LoadAnime(g.group, g.category, item.Key, 0f); }
                        catch (Exception e) { ok = false; failures.Add(name + ": " + e.Message); }
                        if (!ok) continue;
                        yield return null;
                        yield return null;
                        yield return new WaitForEndOfFrame();
                        // Measured and recorded while it runs: Unity says that a stopped animation lasts forever, and
                        // it still says so in the frame after setting it going again.
                        var state = animator.GetCurrentAnimatorStateInfo(0);
                        long offset = stream.BaseStream.Position;
                        int frames = 0;
                        bool loop = false;
                        try { frames = Record(animator, state, height, waist, bones, stream, job, out loop); }
                        catch (Exception e) { failures.Add(name + ": " + e.Message); stream.BaseStream.SetLength(offset); stream.BaseStream.Position = offset; }
                        if (frames == 0) continue;
                        // Then the picture, stopped on the first frame, which is the first key in Blender.
                        float speed = animator.speed;
                        animator.speed = 0f;
                        animator.Play(state.fullPathHash, 0, 0f);
                        yield return null;
                        yield return null;
                        yield return new WaitForEndOfFrame();
                        string preview = "previews/" + saved.ToString("00000") + ".png";
                        try { RenderPreview(cha, bones, head, Path.Combine(folder, preview)); }
                        catch (Exception) { preview = null; }
                        animator.speed = speed;
                        if (saved++ > 0) json.Append(',');
                        json.Append("\n{\"folder\":").Append(Json(g.name)).Append(",\"name\":").Append(Json(name)).Append(",\"file\":").Append(Json(binary))
                            .Append(",\"offset\":").Append(offset).Append(",\"frames\":").Append(frames).Append(",\"loop\":").Append(loop ? "true" : "false")
                            .Append(",\"preview\":").Append(preview == null ? "null" : Json(preview)).Append('}');
                    }
            }
        }
        finally
        {
            animator.speed = 1f;
            EndShots();
            _running = false;
        }
        json.Append("\n],\"failed\":[").Append(string.Join(",", failures.Select(Json).ToArray())).Append("]}\n");
        File.WriteAllText(Path.Combine(folder, "animations.json"), json.ToString(), new UTF8Encoding(false));
    }

    // Where the waist is in the model without posing, from the skin's bind pose.
    static string RestWaist(ChaControl cha, Transform waist)
    {
        foreach (var skin in cha.GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            int index = skin.sharedMesh == null ? -1 : Array.IndexOf(skin.bones, waist);
            if (index >= 0 && index < skin.sharedMesh.bindposes.Length) return Vec(skin.sharedMesh.bindposes[index].inverse.GetColumn(3));
        }
        return "null";
    }

    // Moves the animator by hand, so an animation takes an instant whatever it lasts. A still one is saved as one frame.
    static int Record(Animator animator, AnimatorStateInfo state, Transform height, Transform waist, Transform[] bones, BinaryWriter stream, Job job, out bool loop)
    {
        loop = state.loop && state.length <= job.maxSeconds;       // a cut one does not end where it starts
        float seconds = Mathf.Min(state.length, job.maxSeconds);
        if (float.IsNaN(state.length) || float.IsInfinity(state.length) || seconds <= 0f) seconds = 0f;
        int steps = Mathf.Max(1, Mathf.RoundToInt(seconds * job.fps));
        var positions = new List<Vector3>();
        var rotations = new List<Quaternion[]>();
        bool still = true;
        for (int f = 0; f <= steps; f++)
        {
            // The last frame of a loop is the first one again: Unity wraps 1 to 0.
            animator.Play(state.fullPathHash, 0, seconds > 0f ? f * (seconds / state.length) / steps : 0f);
            animator.Update(0f);
            var inverse = Quaternion.Inverse(height.rotation);
            positions.Add(height.InverseTransformPoint(waist.position));
            rotations.Add(bones.Select(b => inverse * b.rotation).ToArray());
            if (still && f > 0)
                still = (positions[f] - positions[0]).sqrMagnitude < 1e-8f && !rotations[f].Where((q, i) => Quaternion.Angle(q, rotations[0][i]) > 0.05f).Any();
        }
        int count = still ? 1 : positions.Count;
        if (still) loop = false;
        for (int f = 0; f < count; f++)
        {
            stream.Write(positions[f].x); stream.Write(positions[f].y); stream.Write(positions[f].z);
            foreach (var q in rotations[f])
            {
                stream.Write((short)Mathf.RoundToInt(q.x * 32767f)); stream.Write((short)Mathf.RoundToInt(q.y * 32767f));
                stream.Write((short)Mathf.RoundToInt(q.z * 32767f)); stream.Write((short)Mathf.RoundToInt(q.w * 32767f));
            }
        }
        return count;
    }
}
