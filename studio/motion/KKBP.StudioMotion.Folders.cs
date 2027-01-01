using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using BepInEx;
using BepInEx.Bootstrap;
using BepInEx.Configuration;
using HarmonyLib;
using UnityEngine;

// "Export Timeline to VMD" writes every file flat into KKBridge's Output Directory.
// After each export, move what it wrote into Output Directory/<scene .png name>/.
public sealed partial class StudioMotion
{
    private static string sceneName;
    private static float sceneLoadedAt = -100f;
    private ConfigEntry<bool> folderPerScene;
    private static ConfigEntry<bool> autoOutput;
    private Component exportingBridge;
    private DateTime exportStarted;
    private float exportRequestedAt;
    private bool exportPending;
    private bool exportSeen;
    private int movedTakes;
    private bool recoveringFrame;
    private readonly Dictionary<string, long> beforeTake = new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);

    private void BindSceneFolders()
    {
        autoOutput = Config.Bind("Export", "Detect output folder", true,
            "Follows BepInEx/plugins/KKBridge/out next to CharaStudio.exe when the game is moved. Turn it off to keep that path fixed in another installation.");
        try { OutputDirectory(); }
        catch (Exception error) { Logger.LogWarning("KKBridge's output could not be prepared: " + error.Message); }
        folderPerScene = Config.Bind("Export", "Folder per scene", true,
            "Moves what KKBridge exports (VMD, .kkface.json and camera.vmd) to a folder with the name of the scene's .png.");
    }

    private void PatchSceneNames()
    {
        Type studio = Type.GetType("Studio.Studio, Assembly-CSharp");
        if (studio == null || harmony == null) return;
        HarmonyMethod loaded = new HarmonyMethod(typeof(StudioMotion), "BeforeSceneLoad", null);
        foreach (string name in new[] { "LoadScene", "LoadSceneCoroutine" })
        {
            MethodInfo method = studio.GetMethod(name, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
                null, new[] { typeof(string) }, null);
            if (method != null) harmony.Patch(method, prefix: loaded);
        }
        MethodInfo init = studio.GetMethod("InitScene", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
        if (init != null) harmony.Patch(init, postfix: new HarmonyMethod(typeof(StudioMotion), "AfterSceneInit", null));
        MethodInfo save = studio.GetMethod("SaveScene", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
            null, Type.EmptyTypes, null);
        if (save != null) harmony.Patch(save, postfix: new HarmonyMethod(typeof(StudioMotion), "AfterSceneSave", null));
    }

    private static void BeforeSceneLoad(string _path)
    {
        if (String.IsNullOrEmpty(_path)) return;
        sceneName = Path.GetFileNameWithoutExtension(_path);
        sceneLoadedAt = Time.realtimeSinceStartup;
    }

    private static void AfterSceneInit()
    {
        // Loading a scene clears the old one through InitScene first: keep that name.
        if (Time.realtimeSinceStartup - sceneLoadedAt > 10f) sceneName = null;
    }

    private static void AfterSceneSave()
    {
        // Studio names a saved scene after the current time inside SaveScene.
        try
        {
            string folder = Path.Combine(Paths.GameRootPath, Path.Combine("UserData", Path.Combine("studio", "scene")));
            FileInfo newest = new DirectoryInfo(folder).GetFiles("*.png")
                .OrderByDescending(file => file.LastWriteTime).FirstOrDefault();
            if (newest != null && (DateTime.Now - newest.LastWriteTime).TotalSeconds < 30)
                sceneName = Path.GetFileNameWithoutExtension(newest.Name);
        }
        catch (Exception error)
        {
            if (plugin != null) plugin.Logger.LogWarning("The name of the saved scene could not be read: " + error.Message);
        }
    }

    // Called from BeforeStartVmd when KKBridge is allowed to export.
    private void VmdExportStarting(Component instance)
    {
        if (!exportingAll && (folderPerScene == null || !folderPerScene.Value)) return;
        exportingBridge = instance;
        movedTakes = 0;
        beforeTake.Clear();
        try
        {
            string output = OutputDirectory();
            if (!String.IsNullOrEmpty(output) && Directory.Exists(output))
                foreach (FileInfo f in new DirectoryInfo(output).GetFiles())
                    if (IsExportFile(f.Name)) beforeTake[f.Name] = f.LastWriteTimeUtc.Ticks;
        }
        catch (Exception error) { Logger.LogWarning("The previous output could not be read: " + error.Message); }
        takePreview = allPreview ?? Preview(true);   // what is on screen now, before Timeline rewinds
        exportStarted = DateTime.Now.AddSeconds(-2);
        exportRequestedAt = Time.realtimeSinceStartup;
        exportPending = true;
        exportSeen = false;
    }

    private void WatchVmdExport()
    {
        if (!exportPending) return;
        bool exporting = exportingBridge != null && (bool)vmdExporting.GetValue(exportingBridge);
        if (exporting)
        {
            exportSeen = true;
            return;
        }
        // KKBridge refused to start (no Timeline, no character...): nothing to move.
        if (!exportSeen && Time.realtimeSinceStartup - exportRequestedAt < 5f) return;
        exportPending = false;
        string subfolder = exportSubfolder;
        exportSubfolder = null;
        if (!exportSeen) return;
        try
        {
            MoveExport(subfolder);
        }
        catch (Exception error)
        {
            SetStatus("KKBridge exported, but it could not be moved to the scene's folder: " + error.Message);
            Logger.LogError(error);
        }
    }

    private static string OutputDirectory()
    {
        PluginInfo info;
        if (!Chainloader.PluginInfos.TryGetValue("com.rintrint.kkbridge", out info) || info.Instance == null) return null;
        ConfigDefinition key = new ConfigDefinition("Export Settings", "Output Directory");
        if (!info.Instance.Config.ContainsKey(key)) return null;
        var entry = info.Instance.Config[key];
        string configured = entry.BoxedValue as string;
        if (autoOutput == null || !autoOutput.Value) return configured;
        string output = ResolveOutput(Paths.GameRootPath, configured);
        if (output != configured) entry.BoxedValue = output;
        return output;
    }

    // The stock KKBridge config persists an absolute Wine drive and can
    // point at another install after a move. Keep nonstandard destinations.
    private static string ResolveOutput(string gameRoot, string configured)
    {
        const string suffix = "BepInEx/plugins/KKBridge/out";
        string current = (configured ?? "").Trim().Replace('\\', '/').TrimEnd('/');
        if (current.Length != 0 && !current.Equals(suffix, StringComparison.OrdinalIgnoreCase)
            && !current.EndsWith("/" + suffix, StringComparison.OrdinalIgnoreCase))
            return configured;
        string output = Path.Combine(gameRoot, suffix.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(output);
        return output;
    }

    private static bool IsExportFile(string name)
    {
        return name.EndsWith("_timeline.vmd", StringComparison.OrdinalIgnoreCase)
            || name.EndsWith("_timeline.kkface.json", StringComparison.OrdinalIgnoreCase)
            || name.Equals("camera.vmd", StringComparison.OrdinalIgnoreCase);
    }

    // EXPORT ALL fixes the name for its whole run, so an unsaved scene does not get one folder per step.
    private static string SceneFolderName()
    {
        if (allFolderName != null) return allFolderName;
        return sceneName != null ? SafeFolderName(sceneName)
            : "Unsaved scene " + DateTime.Now.ToString("yyyy-MM-dd HH.mm.ss");
    }

    private static string SafeFolderName(string name)
    {
        char[] invalid = Path.GetInvalidFileNameChars();
        string safe = new string(name.Select(c => invalid.Contains(c) ? '_' : c).ToArray()).Trim().TrimEnd('.');
        return safe.Length == 0 ? "scene" : safe;
    }

    private void MoveExport(string subfolder)
    {
        string output = OutputDirectory();
        if (String.IsNullOrEmpty(output) || !Directory.Exists(output))
            throw new DirectoryNotFoundException("KKBridge's output folder does not exist: " + output);
        List<FileInfo> written = new DirectoryInfo(output).GetFiles()
            .Where(file => IsExportFile(file.Name) && file.LastWriteTime >= exportStarted
                && (!beforeTake.ContainsKey(file.Name) || beforeTake[file.Name] != file.LastWriteTimeUtc.Ticks)).ToList();
        if (written.Count == 0) return;

        string name = SceneFolderName();
        string target = Path.Combine(output, name);
        // EXPORT FRAME goes to its own folder, so it never replaces the scene's Timeline export.
        if (!String.IsNullOrEmpty(subfolder)) target = Path.Combine(target, subfolder);
        Directory.CreateDirectory(target);

        // An earlier export of this scene may hold characters that are no longer in it:
        // keep those aside so the folder only lists this export.
        HashSet<string> incoming = new HashSet<string>(written.Select(file => file.Name), StringComparer.OrdinalIgnoreCase);
        int pairs = incoming.Count(file => file.EndsWith("_timeline.kkface.json", StringComparison.OrdinalIgnoreCase)
            && incoming.Contains(file.Substring(0, file.Length - ".kkface.json".Length) + ".vmd"));
        if (exportingAll && pairs == 0) return;
        string previous = null;
        foreach (FileInfo old in new DirectoryInfo(target).GetFiles())
        {
            if (!IsExportFile(old.Name) || (!recoveringFrame && incoming.Contains(old.Name))) continue;
            if (previous == null)
            {
                previous = Path.Combine(target, Path.Combine("anteriores", DateTime.Now.ToString("yyyy-MM-dd HH.mm.ss.fff")));
                Directory.CreateDirectory(previous);
            }
            old.MoveTo(Path.Combine(previous, old.Name));
        }
        foreach (FileInfo file in written)
        {
            string destination = Path.Combine(target, file.Name);
            if (File.Exists(destination)) File.Delete(destination);
            file.MoveTo(destination);
        }
        movedTakes = pairs;
        SavePreview(target, takePreview);
        takePreview = null;
        SetStatus("KKBridge: " + written.Count + " files saved in " + target);
    }
}
