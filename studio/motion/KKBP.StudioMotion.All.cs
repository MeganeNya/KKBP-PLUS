using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Bootstrap;
using BepInEx.Configuration;
using HarmonyLib;
using Studio;
using UnityEngine;
using UnityEngine.UI;

// EXPORT ALL: one button for everything Blender's "Open all" (KKBridge panel) needs, in out/<scene>/:
//   escenario/             EXPORT SCENE (map, items, lights, camera, Timeline animation of items)
//   <n>_<name>_timeline.*  KKBridge's take of every character (VMD + .kkface.json) and camera.vmd;
//                          with no Timeline, the current instant (as EXPORT FRAME)
//   fisicas/<n>_<name>.kkmotion   each character's real Studio physics over the Timeline (30 fps)
//   Export_PMX/<date>_Studio_<name>  each character's KKBP model (KKBP Studio Export, T-pose)
//   personajes/<n>_<name>/ each character's materials and textures as Studio draws them (materiales.json)
//   todo.json              what was exported, which take belongs to which character, and what the scene has ("datos")
public sealed partial class StudioMotion
{
    private const string AllButtonLabel = "EXPORT ALL";
    private const int AllPhysicsRate = 30;   // the take's rate: one capture frame per Blender frame
    private static string allFolderName;
    private Text allButtonText;
    private bool exportingAll;
    private bool allStartingVmd;
    private byte[] allPreview;
    private ConfigEntry<bool> allCharacters, allPhysics, allOnePass;

    // NodesConstraints keeps pulling constrained body bones while KKBP poses the character in T-pose,
    // which bakes them stretched into the export (bust/hip above the head): paused during the KKBP export.
    private static bool pauseConstraints;
    private bool constraintsPatched;

    private sealed class AllCharacter
    {
        public OCIChar info;
        public string name;
        public int takeId;
        public string physics;
        public string kkbpFolder;
        public string kkbpError;
        public string materials;
    }

    private void BindExportAll()
    {
        allCharacters = Config.Bind("Export all", "KKBP characters", true,
            "EXPORT ALL also exports the KKBP model of every character (Export_PMX, in T-pose). It takes ~1 min per character.");
        allPhysics = Config.Bind("Export all", "Scene physics", true,
            "EXPORT ALL also records Studio's real physics (.kkmotion) of every character during the Timeline.");
        allOnePass = Config.Bind("Export all", "One pass", true,
            "EXPORT ALL plays the Timeline once for the scenery, the take and the physics of every character. Off: once for each of them, as before 1.15.0.");
    }

    private RectTransform AddAllButton(Component instance, RectTransform above, Color color, Color textColor)
    {
        Vector2 position = above.anchoredPosition - new Vector2(0f, above.sizeDelta.y + 6f);
        GameObject button = (GameObject)createPanelButton.Invoke(instance, new object[]
        {
            "ExportAllButton", above.parent, AllButtonLabel, position, color, textColor, UserButton(StartExportAll)
        });
        allButtonText = button.GetComponentInChildren<Text>();
        return (RectTransform)button.transform;
    }

    // The panel's own buttons do nothing while EXPORT ALL is running (it calls the same exports itself).
    private Action UserButton(Action action)
    {
        return () =>
        {
            if (exportingAll)
            {
                SetStatus("Wait until EXPORT ALL finishes.");
                return;
            }
            action();
        };
    }

    private void StartExportAll()
    {
        if (writer != null || exportingScene || exportingCard || frameMode || IsVmdExporting())
        {
            SetStatus("An export is already running.");
            return;
        }
        StartCoroutine(ExportAll());
    }

    private void EndExportAll()
    {
        recoveringFrame = false;
        exportingAll = false;
        allStartingVmd = false;
        allFolderName = null;
        allPreview = null;
        pauseConstraints = false;
        if (allButtonText != null) allButtonText.text = AllButtonLabel;
    }

    private void AllStatus(int step, int steps, string message)
    {
        SetStatus("EXPORT ALL " + step + "/" + steps + " · " + message);
        if (allButtonText != null) allButtonText.text = "EXPORTING ALL " + step + "/" + steps + "...";
    }

    private IEnumerator ExportAll()
    {
        exportingAll = true;
        reportedMissingIcon = false;
        // At the end of the frame: before, the arms are not in their place yet and the fringe of the hair is not drawn.
        yield return new WaitForEndOfFrame();
        allPreview = Preview(true);
        float started = Time.realtimeSinceStartup;
        var warnings = new List<string>();
        var characters = new List<AllCharacter>();
        string folder = null;
        string take = null;
        bool scenario = false;
        bool hasTimeline = false;
        float seconds = 0f;
        Exception failure = null;
        try
        {
            string output = OutputDirectory();
            if (String.IsNullOrEmpty(output) || !Directory.Exists(output))
                throw new DirectoryNotFoundException("KKBridge's output folder does not exist: " + output);
            allFolderName = SceneFolderName();
            folder = Path.Combine(output, allFolderName);
            Directory.CreateDirectory(folder);
            foreach (KeyValuePair<int, ObjectCtrlInfo> pair in Studio.Studio.Instance.dicObjectCtrl.OrderBy(p => p.Key).ToArray())
            {
                OCIChar chara = pair.Value as OCIChar;
                if (chara == null || chara.charInfo == null) continue;
                characters.Add(new AllCharacter { info = chara, name = chara.charInfo.chaFile.parameter.fullname });
            }
            try { seconds = GetTimelineDuration(); hasTimeline = seconds > 0f; }
            catch (Exception) { hasTimeline = false; }
        }
        catch (Exception error)
        {
            failure = error;
        }
        if (failure != null)
        {
            SetStatus("EXPORT ALL could not start: " + failure.Message);
            Logger.LogError(failure);
            EndExportAll();
            yield break;
        }

        // With a request, what it says; with the button, everything that the settings say.
        bool doScenery = Wanted("scenery"), doTake = Wanted("motion");
        bool doPhysics = (allParts == null ? allPhysics.Value : allParts.Contains("physics")) && doTake && hasTimeline && characters.Count > 0;
        bool doModels = (allParts == null ? allCharacters.Value : allParts.Contains("characters")) && characters.Count > 0;
        string details = SceneDetails(seconds);
        int steps = (doScenery ? 1 : 0) + (doTake ? 1 : 0) + (doPhysics ? 1 : 0) + (doModels ? 1 : 0);
        int step = 0;

        // 1. Scenario. With a Timeline, the take and the physics are recorded in the frames it plays (see OnePass).
        OnePass pass = null;
        if (allOnePass.Value && doTake && hasTimeline && characters.Count > 0)
        {
            steps -= (doPhysics ? 2 : 1) - (doScenery ? 0 : 1);
            int first = step + 1, all = steps;
            pass = new OnePass { characters = characters, folder = folder, physics = doPhysics,
                report = message => AllStatus(first, all, message) };
        }
        if (doScenery || pass != null) AllStatus(++step, steps, pass == null ? "scenery…" : doScenery ? "scenery, take and physics in one pass…" : "take and physics in one pass…");
        if (doScenery)
        {
            onePass = pass;
            yield return StartCoroutine(ExportScene());
            onePass = null;
        }
        if (pass != null)
        {
            // no animation in the scenery: nothing has played the Timeline yet
            bool ofScenery = pass.started;
            if (!pass.started) yield return StartCoroutine(RunOnePass(pass, 1, 0, null));
            while (IsVmdExporting() || exportPending) yield return null;   // the take is moved to the scene's folder
            if (pass.error == null && movedTakes == 0) pass.error = "KKBridge did not write the take";
            if (pass.error != null)
            {
                warnings.Add("The single pass failed (" + pass.error + "): exported again one by one");
                steps += doPhysics ? 2 : 1;
                foreach (AllCharacter c in characters) c.physics = null;
                pass = null;
                if (ofScenery)
                {
                    AllStatus(step, steps, "scenery…");
                    yield return StartCoroutine(ExportScene());
                }
            }
        }
        scenario = doScenery && File.Exists(Path.Combine(Path.Combine(folder, "escenario"), "escena.json"));
        if (doScenery && !scenario) warnings.Add("the scenery was not exported (see the BepInEx log)");

        // 2. KKBridge's take: every character's body + face and the camera.
        if (pass != null)
        {
            take = "timeline";
            CheckTake(folder, characters, warnings);
            foreach (AllCharacter c in characters)
            {
                int id;
                if (pass.ids.TryGetValue(c.info, out id)) c.takeId = id;
                if (doPhysics && c.physics == null) warnings.Add(c.name.Trim() + (Hidden(c) ? " is hidden in the scene: without physics" : ": no physics"));
            }
            doPhysics = false;
        }
        else if (!doTake) { }
        else if (characters.Count == 0)
            warnings.Add("the scene has no characters: no take");
        else
        {
            AllStatus(++step, steps, hasTimeline ? "Timeline take (VMD, faces and camera)…" : "current frame (no Timeline)…");
            yield return null;
            var ids = new Dictionary<OCIChar, int>();
            for (int attempt = 0; attempt < 2; attempt++)
            {
                bool timelineTake = hasTimeline && attempt == 0;
                ids.Clear();
                recoveringFrame = attempt > 0;
                movedTakes = 0;
                bool startedTake = timelineTake ? StartAllTimelineTake() : StartFrameExport(null);
                while (IsVmdExporting() || exportPending || frameMode)
                {
                    ReadTakeIds(ids);
                    yield return null;
                }
                ReadTakeIds(ids);
                if (startedTake && movedTakes > 0)
                {
                    take = timelineTake ? "timeline" : "fotograma";
                    CheckTake(folder, characters, warnings);
                    break;
                }
                if (!timelineTake || !framePatched) break;
                warnings.Add("The Timeline take failed. Trying to recover only the current frame.");
                AllStatus(step, steps, "recovering the current frame…");
                yield return null;
            }
            recoveringFrame = false;
            if (take == "fotograma" && hasTimeline && doPhysics) { doPhysics = false; steps--; }
            if (take == null) ids.Clear();
            foreach (AllCharacter c in characters)
            {
                int id;
                if (ids.TryGetValue(c.info, out id)) c.takeId = id;
            }
            if (take == null) warnings.Add("KKBridge did not export the take (see the BepInEx log)");
        }

        // 2b. Each character's materials as Studio draws them (Blender's Original mode uses Studio's shaders).
        for (int i = 0; i < characters.Count && Wanted("characters"); i++)
        {
            AllCharacter c = characters[i];
            AllStatus(step, steps, "materials of " + c.name.Trim() + " (" + (i + 1) + "/" + characters.Count + ")…");
            yield return null;
            string sub = "personajes/" + (i + 1) + "_" + SafeFolderName(c.name);
            try
            {
                if (KKBPSceneExport.ExportCharacterMaterials(c.info.charInfo, Path.Combine(folder, sub), c.name.Trim(), warnings) > 0)
                    c.materials = sub;
            }
            catch (Exception error)
            {
                warnings.Add("materials of " + c.name.Trim() + ": " + error.Message);
            }
        }

        // 3. Studio's physics for each character over the whole Timeline.
        if (doPhysics)
        {
            for (int i = 0; i < characters.Count; i++)
            {
                AllCharacter c = characters[i];
                if (Hidden(c)) { warnings.Add(c.name.Trim() + " is hidden in the scene: without physics"); continue; }
                AllStatus(step + 1, steps, "physics of " + c.name.Trim() + " (" + (i + 1) + "/" + characters.Count + ")…");
                string target = Path.Combine(folder, PhysicsFile(i, c));
                yield return StartCoroutine(Capture(true, c.info.charInfo, target, AllPhysicsRate));
                while (writer != null) yield return null;
                if (File.Exists(target)) c.physics = PhysicsFile(i, c);
                else warnings.Add("no physics of " + c.name.Trim());
                yield return null;
            }
            step++;
        }
        else if (allPhysics.Value && Wanted("physics") && characters.Count > 0 && !hasTimeline)
            warnings.Add("no Timeline: there are no physics to record");

        // 4. KKBP model of each character (T-pose, current outfit), through KKBP Studio Export.
        if (doModels)
        {
            step++;
            object panel = null;
            MethodInfo export = null;
            FieldInfo busy = null, lastFolder = null, available = null;
            PluginInfo info;
            if (Chainloader.PluginInfos.TryGetValue("codex.kkbp.studioexport", out info) && info.Instance != null)
            {
                panel = info.Instance;
                Type type = panel.GetType();
                export = AccessTools.Method(type, "Export", new[] { typeof(ChaControl) });
                busy = AccessTools.Field(type, "busy");
                lastFolder = AccessTools.Field(type, "lastFolder");
                available = AccessTools.Field(type, "available");
            }
            if (export == null || busy == null || lastFolder == null)
                warnings.Add("KKBP Studio Export is not loaded: no KKBP models");
            else if (available != null && !(bool)available.GetValue(panel))
                warnings.Add("KKBP Studio Export is not available (see the BepInEx log): no KKBP models");
            else
            {
                PatchConstraints();
                for (int i = 0; i < characters.Count; i++)
                {
                    AllCharacter c = characters[i];
                    AllStatus(step, steps, "KKBP model of " + c.name.Trim() + " (" + (i + 1) + "/" + characters.Count + ")…");
                    yield return null;
                    while ((bool)busy.GetValue(panel)) yield return null;
                    lastFolder.SetValue(panel, null);
                    IEnumerator run = null;
                    bool hidden = Hidden(c);        // with its meshes off, the model would come out without the body: Timeline may show it later
                    if (hidden)
                    {
                        c.info.charInfo.visibleAll = true;
                        for (int frame = 0; frame < 3; frame++) yield return null;
                    }
                    pauseConstraints = true;
                    try
                    {
                        run = (IEnumerator)export.Invoke(panel, new object[] { c.info.charInfo });
                    }
                    catch (Exception error)
                    {
                        c.kkbpError = error.InnerException != null ? error.InnerException.Message : error.Message;
                    }
                    if (run != null) yield return ((MonoBehaviour)panel).StartCoroutine(run);
                    pauseConstraints = false;
                    if (hidden) c.info.charInfo.visibleAll = false;
                    string done = lastFolder.GetValue(panel) as string;
                    if (c.kkbpError == null && !String.IsNullOrEmpty(done) && File.Exists(Path.Combine(done, "STUDIO_EXPORT.txt")))
                        c.kkbpFolder = done.Replace('\\', '/').TrimEnd('/');
                    else
                    {
                        if (c.kkbpError == null) c.kkbpError = "failed (EXPORT_ERROR.txt in " + (done ?? "Export_PMX") + ")";
                        warnings.Add("KKBP model of " + c.name.Trim() + ": " + c.kkbpError);
                    }
                    yield return null;
                }
            }
        }

        try
        {
            WriteAllManifest(folder, characters, scenario, take, warnings, details);
            if (!doTake) SavePreview(folder, allPreview);       // the take has its own
            allFolder = folder;
        }
        catch (Exception error)
        {
            warnings.Add("todo.json could not be written: " + error.Message);
            Logger.LogError(error);
        }
        string summary = "EXPORT ALL finished in " + (Time.realtimeSinceStartup - started).ToString("0") + " s: " + folder;
        if (allWarnings != null) allWarnings.AddRange(warnings);
        if (warnings.Count > 0) summary += " · Warnings: " + String.Join("; ", warnings.ToArray());
        EndExportAll();
        SetStatus(summary);
        statusUntil = Time.realtimeSinceStartup + 20f;
    }

    private void CheckTake(string folder, List<AllCharacter> characters, List<string> warnings)
    {
        if (movedTakes != characters.Count)
            warnings.Add("Takes saved: " + movedTakes + " of " + characters.Count + " characters");
        if (!File.Exists(Path.Combine(folder, "camera.vmd")))
            warnings.Add("no camera.vmd, use the camera of the scenery");
    }

    // KKBridge's "Export Timeline to VMD", started like its own button.
    private bool StartAllTimelineTake()
    {
        try
        {
            ((MonoBehaviour)bridge).StartCoroutine(TimelineTake());
            return true;
        }
        catch (Exception error)
        {
            Logger.LogError(error);
            return false;
        }
    }

    // The take's characterId (KKCHARID) is random per export: read it from KKBridge.FaceCapture while it records,
    // so Blender knows which take belongs to which character even when two have the same name.
    private static void ReadTakeIds(Dictionary<OCIChar, int> ids)
    {
        if (faceByCharacter == null) return;
        IDictionary captures = faceByCharacter.GetValue(null) as IDictionary;
        if (captures == null) return;
        foreach (DictionaryEntry entry in captures)
        {
            OCIChar chara = entry.Key as OCIChar;
            if (chara == null || entry.Value == null) continue;
            FieldInfo id = entry.Value.GetType().GetField("id", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            if (id != null) ids[chara] = (int)id.GetValue(entry.Value);
        }
    }

    private void PatchConstraints()
    {
        if (constraintsPatched) return;
        constraintsPatched = true;
        Type type = Type.GetType("NodesConstraints.NodesConstraints, NodesConstraints");
        if (type == null) return;
        HarmonyMethod skip = new HarmonyMethod(typeof(StudioMotion), "SkipConstraints", null);
        foreach (string name in new[] { "ApplyNodesConstraints", "ApplyConstraints" })
        {
            MethodInfo method = AccessTools.Method(type, name, Type.EmptyTypes);
            if (method == null) continue;
            try { harmony.Patch(method, prefix: skip); }
            catch (Exception error) { Logger.LogWarning("NodesConstraints could not be paused." + name + ": " + error.Message); }
        }
    }

    private static bool SkipConstraints()
    {
        return !pauseConstraints;
    }

    private static string JsonString(string text)
    {
        if (text == null) return "null";
        var sb = new StringBuilder("\"");
        foreach (char ch in text)
        {
            if (ch == '"' || ch == '\\') sb.Append('\\').Append(ch);
            else if (ch < ' ') sb.Append("\\u").Append(((int)ch).ToString("x4"));
            else sb.Append(ch);
        }
        return sb.Append('"').ToString();
    }

    private void WriteAllManifest(string folder, List<AllCharacter> characters, bool scenario, string take, List<string> warnings, string details)
    {
        var json = new StringBuilder();
        json.Append("{\n\"formato\": \"KKBridgeTodo\",\n\"version\": 1,\n");
        json.Append("\"escena\": ").Append(JsonString(allFolderName)).Append(",\n");
        json.Append("\"creado\": ").Append(JsonString(DateTime.Now.ToString("s", CultureInfo.InvariantCulture))).Append(",\n");
        json.Append("\"escenario\": ").Append(scenario ? "\"escenario\"" : "null").Append(",\n");
        json.Append("\"toma\": ").Append(JsonString(take)).Append(",\n");
        json.Append(details);
        json.Append("\"fps_fisicas\": ").Append(AllPhysicsRate).Append(",\n");
        json.Append("\"personajes\": [");
        for (int i = 0; i < characters.Count; i++)
        {
            AllCharacter c = characters[i];
            json.Append(i == 0 ? "\n" : ",\n");
            json.Append("  {\"orden\": ").Append(i + 1);
            json.Append(", \"nombre\": ").Append(JsonString(c.name));
            json.Append(", \"id_toma\": ").Append(c.takeId);
            json.Append(", \"fisicas\": ").Append(JsonString(c.physics));
            json.Append(", \"materiales\": ").Append(JsonString(c.materials));
            json.Append(", \"kkbp\": ").Append(JsonString(c.kkbpFolder == null ? null : Path.GetFileName(c.kkbpFolder)));
            json.Append(", \"kkbp_ruta\": ").Append(JsonString(c.kkbpFolder));
            json.Append(", \"error_kkbp\": ").Append(JsonString(c.kkbpError));
            json.Append("}");
        }
        json.Append("\n],\n\"avisos\": [");
        for (int i = 0; i < warnings.Count; i++)
            json.Append(i == 0 ? "" : ", ").Append(JsonString(warnings[i]));
        json.Append("]\n}\n");
        File.WriteAllText(Path.Combine(folder, "todo.json"), json.ToString(), new UTF8Encoding(false));
    }
}
