// Breast and butt physics (DynamicBone_Ver02) for Blender's "Live physics".
// KKBP writes those chains to KK_DynamicBoneData.json with every parameter at 0, so after
// KKBP saves its JSON files this writes KK_DynamicBoneVer02Data.json in the same folder:
// the live parameters of every DynamicBone_Ver02 of the exported character.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using BepInEx.Logging;
using HarmonyLib;
using UnityEngine;

static class BustPhysicsExport
{
    public const string FileName = "KK_DynamicBoneVer02Data.json";
    static ManualLogSource _log;
    // Private in the game's DynamicBone_Ver02.
    static readonly FieldInfo WeightField = AccessTools.Field(typeof(DynamicBone_Ver02), "Weight");
    static readonly FieldInfo ParticlesField = AccessTools.Field(typeof(DynamicBone_Ver02), "Particles");

    // The game's recent frame times. With IllusionFixes' KK_Fix_DynamicBones the bounce depends on
    // the frame rate, so the export records it: the median, so the export's own stall does not count.
    static readonly float[] FrameTimes = new float[600];
    static int _frameCount;

    public static void SampleFrame(float deltaTime)
    {
        if (deltaTime <= 0f) return;
        FrameTimes[_frameCount % FrameTimes.Length] = deltaTime;
        _frameCount++;
    }

    public static float GameFps()
    {
        int n = Math.Min(_frameCount, FrameTimes.Length);
        if (n < 30) return 0f;
        var times = new float[n];
        Array.Copy(FrameTimes, times, n);
        Array.Sort(times);
        float median = times[n / 2];
        return median > 0f ? 1f / median : 0f;
    }

    public static void Install(ManualLogSource log)
    {
        _log = log;
        var builder = AccessTools.TypeByName("PmxBuilder");
        var target = builder == null ? null : AccessTools.Method(builder, "ExportAllDataLists");
        if (target == null)
        {
            log.LogWarning("KKBP Exporter is not loaded: breast and butt physics will not be exported.");
            return;
        }
        new Harmony("codex.kkbp.bustphysics").Patch(target,
            postfix: new HarmonyMethod(typeof(BustPhysicsExport).GetMethod("AfterExport", BindingFlags.Static | BindingFlags.NonPublic)));
    }

    static void AfterExport(object __instance)
    {
        // Never let a failure here break KKBP's export.
        try
        {
            var field = AccessTools.Field(__instance.GetType(), "savePath");
            string folder = field == null ? null : field.GetValue(__instance) as string;
            if (string.IsNullOrEmpty(folder) || !Directory.Exists(folder)) return;
            // KKBP reads the character it exports from the active BodyTop; use the same one.
            var body = GameObject.Find("BodyTop");
            if (body == null) return;
            var chains = body.GetComponentsInChildren<DynamicBone_Ver02>(true);
            var cha = body.GetComponentInParent<ChaControl>();
            string name = cha != null && cha.fileParam != null ? cha.fileParam.fullname : body.name;
            File.WriteAllText(Path.Combine(folder, FileName), Build(name, chains), new UTF8Encoding(false));
            _log.LogInfo("Breast and butt physics: " + chains.Length + " chains → " + Path.Combine(folder, FileName));
        }
        catch (Exception e)
        {
            _log.LogWarning("Breast and butt physics could not be exported: " + e.Message);
        }
    }

    static string F(float v) { return v.ToString("R", CultureInfo.InvariantCulture); }
    static string V(Vector3 v) { return "[" + F(v.x) + "," + F(v.y) + "," + F(v.z) + "]"; }
    static string B(bool v) { return v ? "true" : "false"; }

    static string S(string s)
    {
        if (s == null) return "null";
        var sb = new StringBuilder("\"");
        foreach (char c in s)
        {
            if (c == '"' || c == '\\') sb.Append('\\').Append(c);
            else if (c < ' ') sb.Append("\\u").Append(((int)c).ToString("x4"));
            else sb.Append(c);
        }
        return sb.Append('"').ToString();
    }

    static string N(Component c) { return c == null ? "null" : S(c.name); }

    static string Build(string character, DynamicBone_Ver02[] chains)
    {
        var colliders = new Dictionary<string, DynamicBoneCollider>();
        var sb = new StringBuilder();
        sb.Append("{\"format\":\"KKBPDynamicBoneVer02\",\"version\":1,\"character\":").Append(S(character))
          .Append(",\"space\":\"Unity world, left handed Y up\"")
          .Append(",\"gameFps\":").Append(Mathf.RoundToInt(GameFps()))
          .Append(",\"vSyncCount\":").Append(QualitySettings.vSyncCount)
          .Append(",\"refreshRate\":").Append(Screen.currentResolution.refreshRate)
          .Append(",\"illusionFixesSkip\":").Append(B(AccessTools.TypeByName("IllusionFixes.DynamicBonesFix") != null))
          .Append(",\"chains\":[");
        for (int c = 0; c < chains.Length; c++)
        {
            var d = chains[c];
            if (c > 0) sb.Append(',');
            sb.Append("\n{\"component\":").Append(S(d.gameObject.name)).Append(",\"comment\":").Append(S(d.Comment))
              .Append(",\"root\":").Append(N(d.Root))
              .Append(",\"enabledDuringExport\":").Append(B(d.enabled && d.gameObject.activeInHierarchy))
              .Append(",\"weight\":").Append(F((float)WeightField.GetValue(d)))
              .Append(",\"updateRate\":").Append(F(d.UpdateRate))
              .Append(",\"reflectSpeed\":").Append(F(d.ReflectSpeed))
              .Append(",\"heavyLoopMaxCount\":").Append(d.HeavyLoopMaxCount)
              .Append(",\"gravity\":").Append(V(d.Gravity))
              .Append(",\"force\":").Append(V(d.Force))
              .Append(",\"colliders\":[");
            bool first = true;
            foreach (var col in d.Colliders ?? new List<DynamicBoneCollider>())
            {
                if (col == null) continue;
                if (!first) sb.Append(',');
                first = false;
                sb.Append(S(col.name));
                colliders[col.name] = col;
            }
            sb.Append("],\"particles\":[");
            var ps = ParticlesField.GetValue(d) as List<DynamicBone_Ver02.Particle> ?? new List<DynamicBone_Ver02.Particle>();
            for (int i = 0; i < ps.Count; i++)
            {
                var p = ps[i];
                if (i > 0) sb.Append(',');
                sb.Append("\n {\"name\":").Append(N(p.Transform)).Append(",\"parent\":").Append(p.ParentIndex)
                  .Append(",\"ref\":").Append(N(p.refTrans))
                  .Append(",\"damping\":").Append(F(p.Damping)).Append(",\"elasticity\":").Append(F(p.Elasticity))
                  .Append(",\"stiffness\":").Append(F(p.Stiffness)).Append(",\"inert\":").Append(F(p.Inert))
                  .Append(",\"radius\":").Append(F(p.Radius))
                  .Append(",\"rotationCalc\":").Append(B(p.IsRotationCalc))
                  .Append(",\"scaleNextBoneLength\":").Append(F(p.ScaleNextBoneLength))
                  .Append(",\"moveLimit\":").Append(B(p.IsMoveLimit))
                  .Append(",\"moveLimitMin\":").Append(V(p.MoveLimitMin)).Append(",\"moveLimitMax\":").Append(V(p.MoveLimitMax))
                  .Append(",\"keepLengthMin\":").Append(F(p.KeepLengthLimitMin)).Append(",\"keepLengthMax\":").Append(F(p.KeepLengthLimitMax))
                  .Append(",\"crush\":").Append(B(p.IsCrush))
                  .Append(",\"crushMoveAreaMin\":").Append(F(p.CrushMoveAreaMin)).Append(",\"crushMoveAreaMax\":").Append(F(p.CrushMoveAreaMax))
                  .Append(",\"crushAddXYMin\":").Append(F(p.CrushAddXYMin)).Append(",\"crushAddXYMax\":").Append(F(p.CrushAddXYMax))
                  .Append(",\"endOffset\":").Append(V(p.EndOffset))
                  .Append(",\"localPosition\":").Append(V(p.LocalPosition))
                  .Append(",\"initLocalScale\":").Append(V(p.InitLocalScale))
                  .Append('}');
            }
            sb.Append("]}");
        }
        sb.Append("\n],\"colliders\":{");
        bool firstCollider = true;
        foreach (var pair in colliders)
        {
            var col = pair.Value;
            if (!firstCollider) sb.Append(',');
            firstCollider = false;
            sb.Append("\n").Append(S(pair.Key)).Append(":{\"center\":").Append(V(col.m_Center))
              .Append(",\"radius\":").Append(F(col.m_Radius)).Append(",\"height\":").Append(F(col.m_Height))
              .Append(",\"direction\":").Append((int)col.m_Direction).Append(",\"bound\":").Append((int)col.m_Bound).Append('}');
        }
        sb.Append("\n}}\n");
        return sb.ToString();
    }

    // For characters exported before this existed: same file for the selected character.
    public static string WriteFor(ChaControl cha, string folder)
    {
        var chains = cha.GetComponentsInChildren<DynamicBone_Ver02>(true);
        string path = Path.Combine(folder, FileName);
        File.WriteAllText(path, Build(cha.fileParam.fullname, chains), new UTF8Encoding(false));
        return path;
    }
}
