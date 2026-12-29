// The base body of the installed game, for KK Sliders.
// The first time CharaStudio opens with this plugin it writes UserData/KKBP/KK_AverageBody.json: the skeleton, the body
// and the first head of the game as they are before any card, and how the sliders move them. KK Sliders puts that body
// inside other characters, so it needs nothing of the game of its own.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using BepInEx;
using BepInEx.Logging;
using UnityEngine;

static class AverageBody
{
    const string Base = "chara/oo_base.unity3d", Shapes = "list/customshape.unity3d", Manifest = "abdata";
    static readonly string[] Wanted = { "o_body_a", "o_tang", "cf_O_face", "cf_O_mayuge", "cf_O_eyeline", "cf_O_eyeline_low", "cf_O_tooth",
                                        "cf_Ohitomi_L", "cf_Ohitomi_R", "cf_Ohitomi_L02", "cf_Ohitomi_R02" };

    public static string FilePath { get { return Path.Combine(Path.Combine(Path.Combine(Paths.GameRootPath, "UserData"), "KKBP"), "KK_AverageBody.json"); } }

    public static IEnumerator WriteOnce(ManualLogSource log)
    {
        if (File.Exists(FilePath)) yield break;
        while (!Studio.Studio.IsInstance() || !Singleton<Manager.Character>.IsInstance() || Singleton<Manager.Character>.Instance.chaListCtrl == null)
            yield return new WaitForSeconds(2f);
        yield return new WaitForSeconds(3f);
        try
        {
            string text = Build();
            Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
            File.WriteAllText(FilePath + ".new", text, new UTF8Encoding(false));
            File.Move(FilePath + ".new", FilePath);
            log.LogInfo("The base body for KK Sliders is ready.");
        }
        catch (Exception e)
        {
            log.LogWarning("The base body for KK Sliders could not be written: " + e.Message);
        }
    }

    public static string Build()
    {
        var made = new List<GameObject>();
        try
        {
            var bones = Load(made, Base, "p_cf_body_bone", Manifest);
            var headBones = Load(made, Base, "p_cf_head_bone", Manifest);
            headBones.transform.SetParent(Array.Find(bones.GetComponentsInChildren<Transform>(true), t => t.name == "cf_s_head"), false);
            var info = Singleton<Manager.Character>.Instance.chaListCtrl.GetListInfo(ChaListDefine.CategoryNo.bo_head, 0);
            string bundle = info.GetInfo(ChaListDefine.KeyType.MainAB), manifest = info.GetInfo(ChaListDefine.KeyType.MainManifest);
            var body = new ShapeBodyInfoFemale();
            body.InitShapeInfo(Manifest, Base, Shapes, "cf_anmShapeBody", "cf_custombody", bones.transform, 1);
            var face = new ShapeHeadInfoFemale();
            face.InitShapeInfo(manifest, bundle, Shapes, info.GetInfo(ChaListDefine.KeyType.ShapeAnime), "cf_customhead", headBones.transform, 1);

            var sb = new StringBuilder("{\"format\":1,\n");
            SliderTable.Tables(sb, body, face, 0);
            sb.Append(",\n\"bones\":[");
            int count = 0;
            foreach (var bone in bones.GetComponentsInChildren<Transform>(true))
            {
                Vector3 p = bone.localPosition, s = bone.localScale;
                Quaternion q = bone.localRotation;
                sb.Append(count++ > 0 ? ",\n" : "").Append('[').Append(SliderTable.Text(bone.name)).Append(',');
                sb.Append(SliderTable.Text(bone == bones.transform ? "" : bone.parent.name));
                foreach (float x in new[] { p.x, p.y, p.z, q.x, q.y, q.z, q.w, s.x, s.y, s.z }) sb.Append(',').Append(SliderTable.Number(x));
                sb.Append(']');
            }
            sb.Append("],\n\"meshes\":[");
            count = 0;
            foreach (var part in new[] { Load(made, Base, "p_cf_body_00", Manifest), Load(made, bundle, info.GetInfo(ChaListDefine.KeyType.MainData), manifest) })
                foreach (var skin in part.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                    if (skin.sharedMesh != null && Array.IndexOf(Wanted, skin.name) >= 0)
                        AddMesh(sb.Append(count++ > 0 ? ",\n" : ""), skin);
            return sb.Append("]}\n").ToString();
        }
        finally
        {
            foreach (var item in made) if (item != null) UnityEngine.Object.Destroy(item);
        }
    }

    static GameObject Load(List<GameObject> made, string bundle, string asset, string manifest)
    {
        var item = CommonLib.LoadAsset<GameObject>(bundle, asset, true, manifest);
        if (item == null) throw new Exception(asset + " was not found in " + bundle);
        item.SetActive(false);
        made.Add(item);
        return item;
    }

    static void AddMesh(StringBuilder sb, SkinnedMeshRenderer skin)
    {
        var mesh = skin.sharedMesh;
        sb.Append("{\"name\":").Append(SliderTable.Text(skin.name)).Append(",\"material\":");
        sb.Append(SliderTable.Text(skin.sharedMaterial == null ? "" : skin.sharedMaterial.name)).Append(",\"bones\":[");
        for (int i = 0; i < skin.bones.Length; i++)
            sb.Append(i > 0 ? "," : "").Append(SliderTable.Text(skin.bones[i] == null ? "" : skin.bones[i].name));
        sb.Append("],\"bind\":[");
        var poses = mesh.bindposes;
        for (int i = 0; i < poses.Length * 12; i++) sb.Append(i > 0 ? "," : "").Append(SliderTable.Number(poses[i / 12][i % 12 / 4, i % 4]));
        sb.Append("],\"points\":[");
        var points = mesh.vertices;
        for (int i = 0; i < points.Length * 3; i++) sb.Append(i > 0 ? "," : "").Append(SliderTable.Number(points[i / 3][i % 3]));
        sb.Append("],\"weights\":[");               // bone and weight, four times for each point
        var weights = mesh.boneWeights;
        for (int i = 0; i < weights.Length; i++)
        {
            var w = weights[i];
            sb.Append(i > 0 ? "," : "").Append(w.boneIndex0).Append(',').Append(SliderTable.Number(w.weight0)).Append(',').Append(w.boneIndex1).Append(',').Append(SliderTable.Number(w.weight1));
            sb.Append(',').Append(w.boneIndex2).Append(',').Append(SliderTable.Number(w.weight2)).Append(',').Append(w.boneIndex3).Append(',').Append(SliderTable.Number(w.weight3));
        }
        sb.Append("],\"triangles\":[");
        var triangles = mesh.triangles;
        for (int i = 0; i < triangles.Length; i++) sb.Append(i > 0 ? "," : "").Append(triangles[i]);
        sb.Append("]}");
    }
}
