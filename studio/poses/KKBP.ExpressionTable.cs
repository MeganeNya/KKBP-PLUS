// The expressions of the exported character, for the face keys in Blender.
// KKBP writes each expression only as open or as shut as the face was at that moment, so in Blender the mouths
// came out shut. After KKBP saves its files, this writes next to them which blend shapes every expression of
// this character uses open and shut, read from the character itself while the game runs.
using System;
using System.IO;
using System.Reflection;
using System.Text;
using BepInEx.Logging;
using HarmonyLib;
using UnityEngine;

static class ExpressionTable
{
    public const string FileName = "KK_ExpressionTable.json";
    static ManualLogSource _log;

    public static void Install(ManualLogSource log)
    {
        _log = log;
        var builder = AccessTools.TypeByName("PmxBuilder");
        var target = builder == null ? null : AccessTools.Method(builder, "ExportAllDataLists");
        if (target == null) return;      // BustPhysicsExport already says that KKBP Exporter is not loaded
        new Harmony("codex.kkbp.expressiontable").Patch(target,
            postfix: new HarmonyMethod(typeof(ExpressionTable).GetMethod("AfterExport", BindingFlags.Static | BindingFlags.NonPublic)));
    }

    static void AfterExport(object __instance)
    {
        // Never let a failure here break KKBP's export.
        try
        {
            var field = AccessTools.Field(__instance.GetType(), "savePath");
            string folder = field == null ? null : field.GetValue(__instance) as string;
            var body = GameObject.Find("BodyTop");       // the character KKBP exports
            var cha = body == null ? null : body.GetComponentInParent<ChaControl>();
            if (cha == null || string.IsNullOrEmpty(folder) || !Directory.Exists(folder)) return;
            File.WriteAllText(Path.Combine(folder, FileName), Build(cha), new UTF8Encoding(false));
        }
        catch (Exception e)
        {
            _log.LogWarning("The table of expressions could not be exported: " + e.Message);
        }
    }

    public static string Build(ChaControl cha)
    {
        return "{\"Eye\":" + Control(cha.eyesCtrl) + ",\n\"Mouth\":" + Control(cha.mouthCtrl) + ",\n\"Eyebrow\":" + Control(cha.eyebrowCtrl) + "}\n";
    }

    static string Control(FBSBase control)
    {
        var sb = new StringBuilder("[");
        int count = 0;
        if (control != null && control.FBSTarget != null)
            foreach (var target in control.FBSTarget) count = Math.Max(count, target.PtnSet.Length);
        for (int i = 0; i < count; i++)
        {
            var open = new StringBuilder();
            var closed = new StringBuilder();
            foreach (var target in control.FBSTarget)
            {
                var skin = target.GetSkinnedMeshRenderer();
                if (skin == null || skin.sharedMesh == null || i >= target.PtnSet.Length) continue;
                Add(open, skin.sharedMesh, target.PtnSet[i].Open);
                Add(closed, skin.sharedMesh, target.PtnSet[i].Close);
            }
            sb.Append(i > 0 ? ",\n " : "").Append("{\"open\":[").Append(open).Append("],\"closed\":[").Append(closed).Append("]}");
        }
        return sb.Append(']').ToString();
    }

    static void Add(StringBuilder list, Mesh mesh, int index)
    {
        if (index < 0 || index >= mesh.blendShapeCount) return;
        list.Append(list.Length > 0 ? "," : "").Append('"').Append(mesh.GetBlendShapeName(index).Replace("\\", "\\\\").Replace("\"", "\\\"")).Append('"');
    }
}
