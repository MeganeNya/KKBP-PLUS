// Fixes the export folder of the KKBP Studio Export panel (KKBP.StudioExport.dll, no source).
// The panel names the folder "<date>_Studio_<fullname>". KK's fullname is "<last name> <first name>",
// so a character with no first name ends in a space ("Lina "). Windows, and Wine, drop a trailing
// space or dot from the folder they create, so the folder is "…_Lina" while every file is written
// to "…_Lina \file", which does not exist: the export stops at CreateCharacterInfoData.
// Before the panel hands the folder to KKBP, this patch drops the trailing spaces and dots from it.
using System;
using System.IO;
using System.Reflection;
using BepInEx.Logging;
using HarmonyLib;

static class ExportFolderName
{
    static ManualLogSource _log;
    static Type _panelType;
    static FieldInfo _lastFolder;

    public static void Install(ManualLogSource log)
    {
        _log = log;
        _panelType = AccessTools.TypeByName("KKBPStudio.Plugin");
        var target = _panelType == null ? null : AccessTools.Method(_panelType, "Field",
            new Type[] { typeof(object), typeof(string), typeof(object) });
        _lastFolder = _panelType == null ? null : AccessTools.Field(_panelType, "lastFolder");
        if (target == null || _lastFolder == null)
        {
            log.LogWarning("KKBP Studio Export is not loaded: the name of the export folder is not fixed.");
            return;
        }
        new Harmony("codex.kkbp.exportfoldername").Patch(target,
            prefix: new HarmonyMethod(typeof(ExportFolderName).GetMethod("BeforeField", BindingFlags.Static | BindingFlags.NonPublic)));
    }

    // "…/name /" → "…/name/". Returns null when nothing changes.
    static string Fix(string path)
    {
        string folder = path.TrimEnd('/', '\\');
        int cut = Math.Max(folder.LastIndexOf('/'), folder.LastIndexOf('\\')) + 1;
        string leaf = folder.Substring(cut);
        string fixedLeaf = leaf.TrimEnd(' ', '.');
        if (fixedLeaf == leaf) return null;
        if (fixedLeaf.Length == 0) fixedLeaf = "character";
        return folder.Substring(0, cut) + fixedLeaf + path.Substring(folder.Length);
    }

    static void BeforeField(string __1, ref object __2)
    {
        // Never let a failure here break the export.
        try
        {
            if (__1 != "baseSavePath") return;
            string path = __2 as string;
            if (path == null) return;
            string fixedPath = Fix(path);
            if (fixedPath == null) return;
            Directory.CreateDirectory(fixedPath);
            __2 = fixedPath;
            // The panel also writes EXPORT_ERROR.txt / STUDIO_EXPORT.txt and opens the folder from lastFolder.
            foreach (var info in BepInEx.Bootstrap.Chainloader.PluginInfos.Values)
            {
                if (info.Instance == null || info.Instance.GetType() != _panelType) continue;
                _lastFolder.SetValue(info.Instance, fixedPath.TrimEnd('/', '\\'));
            }
            _log.LogInfo("Export folder fixed (space or dot at the end of the name): " + fixedPath);
        }
        catch (Exception e)
        {
            _log.LogWarning("The export folder could not be fixed: " + e.Message);
        }
    }
}
