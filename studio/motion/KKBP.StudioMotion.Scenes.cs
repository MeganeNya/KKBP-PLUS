using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Bootstrap;
using HarmonyLib;
using Studio;
using UnityEngine;

// A whole scene that the launcher asks for: CharaStudio opens it, does EXPORT ALL with the parts that were chosen, and is left
// with an empty scene again. It is asked as a card is (Cards.cs):
//   request.json  {"id", "scene", "name", "parts", "clothes"}   scene: a scene file of this game. name: of its folder in out/,
//                 with the parts behind when they are not all. parts: some of AllParts.
//                 clothes: a folder of UserData/coordinate, as it is written inside of it
//   status.json   state: waiting (the user has a scene open), working, done or error; folder: the one of the scene inside out/
//   cancel        a file: nothing has been opened yet, and nobody waits for it any more
// A scene that the user has open is never closed: it waits until it is empty.
public sealed partial class StudioMotion
{
    private static readonly string[] AllParts = { "scenery", "characters", "motion", "physics", "camera", "clothes" };
    private const float SceneSettle = 5f;     // the plugins finish some frames after the scene is loaded,
    private const int SceneSettleFrames = 150;      // and a computer that is busy makes few of them in those seconds
    private const int ClothesWidth = 252, ClothesHeight = 352;   // the picture of a card of the game
    private HashSet<string> allParts;         // the ones that were asked for; null: the button, with everything
    private string allFolder, askedScene;
    private List<string> allWarnings;
    private float nextSceneAnswer;

    private bool Wanted(string part) { return allParts == null || allParts.Contains(part); }

    // What EXPORT ALL is doing now, for who asked.
    private void WatchScene()
    {
        if (askedScene == null || Time.realtimeSinceStartup < nextSceneAnswer) return;
        nextSceneAnswer = Time.realtimeSinceStartup + 1f;
        CardAnswer(askedScene, "working", status, null);
    }

    private static bool SceneIsEmpty()
    {
        Studio.Studio studio = Studio.Studio.Instance;
        return studio.dicObjectCtrl.Count == 0 && studio.sceneInfo.map < 0;
    }

    private IEnumerator ExportSceneFile(CardRequest request)
    {
        string id = request.id, problem = null, cancel = Path.Combine(cardFolder, "cancel");
        string name = String.IsNullOrEmpty(request.name) ? Path.GetFileNameWithoutExtension(request.scene) : request.name;
        float started = Time.realtimeSinceStartup;
        allFolder = null;
        while (!SceneIsEmpty() && problem == null)
        {
            CardAnswer(id, "waiting", "Your CharaStudio has a scene open. Save it and start an empty one, and this goes on by itself", null);
            for (float until = Time.realtimeSinceStartup + 1f; Time.realtimeSinceStartup < until;) yield return null;
            if (File.Exists(cancel)) problem = "Cancelled";
        }
        bool opened = problem == null;
        if (opened)
        {
            CardAnswer(id, "working", "Opening the scene", null);
            SetStatus("The launcher asked for " + name + ": opening it…");
            yield return null;
            IEnumerator loading = null;
            try
            {
                if (!File.Exists(request.scene)) throw new FileNotFoundException("the file is not there");
                loading = Studio.Studio.Instance.LoadSceneCoroutine(request.scene);
            }
            catch (Exception error) { problem = "The scene could not be opened: " + error.Message; Logger.LogError(error); }
            while (loading != null)
            {
                try { if (!loading.MoveNext()) break; }
                catch (Exception error) { problem = "The scene could not be opened: " + error.Message; Logger.LogError(error); break; }
                yield return loading.Current;
            }
            float from = Time.realtimeSinceStartup;
            for (int frame = 0; (frame < SceneSettleFrames || Time.realtimeSinceStartup < from + SceneSettle) && Time.realtimeSinceStartup < from + 8f * SceneSettle; frame++)
                yield return null;
            if (problem == null && SceneIsEmpty()) problem = "There is nothing in that scene, or this game cannot read it";
        }
        if (problem == null)
        {
            allParts = new HashSet<string>((request.parts ?? new string[0]).Where(part => AllParts.Contains(part)));
            string[] whole = AllParts.Where(part => part != "clothes").ToArray(), some = whole.Where(part => allParts.Contains(part)).ToArray();
            // a folder of its own: with some parts only, it must not write over the whole scene exported before
            sceneName = some.Length == whole.Length ? name : name + " (" + String.Join(", ", some) + ")";
            allFolder = null;
            allWarnings = new List<string>();
            askedScene = id;
            SetStatus("Exporting " + name);
            var clothes = new List<string>();
            yield return new WaitForEndOfFrame();       // the pictures: before, the arms are not in their place yet
            if (allParts.Contains("clothes")) SaveClothes(name, request.clothes, clothes);
            yield return null;
            if (allParts.Any(part => part != "clothes")) yield return StartCoroutine(ExportAll());
            askedScene = null;
            problem = allFolder == null && allParts.Any(part => part != "clothes") ? status : null;
            if (clothes.Count > 0 && problem == null)
                File.WriteAllText(Path.Combine(cardFolder, "clothes.json"), "[" + String.Join(", ", clothes.Select(file => JsonString(file)).ToArray()) + "]", new UTF8Encoding(false));
            allParts = null;
        }
        if (opened)
        {
            try { Studio.Studio.Instance.InitScene(false); }
            catch (Exception error) { Logger.LogError("The scene could not be closed: " + error.Message); }
            sceneName = null;
        }
        for (float until = Time.realtimeSinceStartup + 1f; Time.realtimeSinceStartup < until;) yield return null;
        exportingCard = false;
        CardAnswer(id, problem == null ? "done" : "error", problem ?? name + " exported in " + (Time.realtimeSinceStartup - started).ToString("0") + " s",
            allFolder == null ? null : Path.GetFileName(allFolder));
        SetStatus(problem ?? name + " is ready for Blender.");
    }

    // ---------------------------------------------------------------- what the scene has, for its card in Blender's library

    private string SceneDetails(float seconds)
    {
        Studio.Studio studio = Studio.Studio.Instance;
        var json = new StringBuilder("\"datos\": {");
        json.Append("\"partes\": [").Append(String.Join(", ", AllParts.Where(part => part != "clothes" && Wanted(part)).Select(part => JsonString(part)).ToArray())).Append("]");
        json.Append(", \"segundos\": ").Append(seconds.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture));
        int map = studio.sceneInfo.map;
        string place = null;
        if (map >= 0 && Singleton<Info>.IsInstance() && Singleton<Info>.Instance.dicMapLoadInfo.ContainsKey(map))
            place = Singleton<Info>.Instance.dicMapLoadInfo[map].name;
        json.Append(", \"mapa\": ").Append(JsonString(place));
        ObjectCtrlInfo[] objects = studio.dicObjectCtrl.Values.ToArray();
        json.Append(", \"personajes\": ").Append(objects.Count(o => o is OCIChar));
        json.Append(", \"objetos\": ").Append(objects.Count(o => o is OCIItem));
        json.Append(", \"luces\": ").Append(objects.Count(o => o is OCILight));
        json.Append(", \"camaras\": ").Append(objects.Count(o => o is OCICamera));
        return json.Append("},\n").ToString();
    }

    // ---------------------------------------------------------------- the clothes of its characters

    // Each character's clothes as a clothes file of the game, with a picture of them: that is what the library makes outfits from.
    private void SaveClothes(string scene, string folder, List<string> saved)
    {
        string inside = String.IsNullOrEmpty(folder) ? "KKBP Plus" : folder;
        string root = Path.Combine(Path.Combine(Paths.GameRootPath, "UserData"), Path.Combine("coordinate", inside));
        int number = 0;
        foreach (KeyValuePair<int, ObjectCtrlInfo> pair in Studio.Studio.Instance.dicObjectCtrl.OrderBy(p => p.Key).ToArray())
        {
            OCIChar chara = pair.Value as OCIChar;
            if (chara == null || chara.charInfo == null) continue;
            number++;
            string name = chara.charInfo.chaFile.parameter.fullname.Trim();
            ChaFileCoordinate clothes = chara.charInfo.nowCoordinate;
            byte[] picture = clothes.pngData;
            string title = clothes.coordinateName;
            try
            {
                Directory.CreateDirectory(root);
                string file = SafeFolderName(scene + " - " + number + " " + name) + ".png";
                clothes.pngData = ClothesPicture(chara.charInfo) ?? Preview(true);
                clothes.coordinateName = name + " (" + scene + ")";
                TellClothesAreSaved(chara.charInfo, clothes);
                clothes.SaveFile(Path.Combine(root, file));
                saved.Add(inside.Replace('\\', '/') + "/" + file);
            }
            catch (Exception error)
            {
                allWarnings.Add("the clothes of " + name + ": " + error.Message);
                Logger.LogError(error);
            }
            finally
            {
                clothes.pngData = picture;
                clothes.coordinateName = title;
            }
        }
    }

    // KKAPI only lets the plugins write their part (materials, overlays) when the clothes are saved in the character maker.
    private void TellClothesAreSaved(ChaControl character, ChaFileCoordinate clothes)
    {
        Type type = Type.GetType("KKAPI.Chara.CharacterApi, KKAPI");
        MethodInfo method = type == null ? null : type.GetMethod("OnCoordinateBeingSaved", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic,
            null, new[] { typeof(ChaControl), typeof(ChaFileCoordinate) }, null);
        if (method == null) { allWarnings.Add("this KKAPI does not save the materials of the clothes"); return; }
        method.Invoke(null, new object[] { character, clothes });
    }

    // The character alone, from the front, in the shape of a card.
    private byte[] ClothesPicture(ChaControl character)
    {
        Camera main = Camera.main;
        if (main == null || character.objBodyBone == null) return null;
        // The bones of the body. Not the boxes of the meshes, which the game makes much bigger than what they have, nor the bones of
        // each piece of clothes, which are another skeleton with the arms open.
        Transform[] own = character.objBodyBone.GetComponentsInChildren<Transform>(true).Where(t => t.name.StartsWith("cf_j_", StringComparison.Ordinal)).ToArray();
        if (own.Length == 0) return null;
        var hidden = new List<Renderer>();
        var mine = new HashSet<Renderer>(character.GetComponentsInChildren<Renderer>(true));
        RenderTexture target = null, active = RenderTexture.active;
        Texture2D image = null;
        GameObject holder = null;
        try
        {
            foreach (Renderer other in UnityEngine.Object.FindObjectsOfType<Renderer>())
                if (other.enabled && !mine.Contains(other)) { other.enabled = false; hidden.Add(other); }
            Bounds bounds = new Bounds(own[0].position, Vector3.zero);
            foreach (Transform bone in own) bounds.Encapsulate(bone.position);
            bounds.Expand(new Vector3(0.3f, 0.5f, 0.3f) * character.transform.lossyScale.y);      // the head, the hair and the shoes
            holder = new GameObject("KKBP clothes picture");
            Camera camera = holder.AddComponent<Camera>();
            camera.CopyFrom(main);
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = new Color(0.16f, 0.2f, 0.28f, 1f);
            camera.fieldOfView = 20f;
            Vector3 front = character.transform.forward;
            float half = Mathf.Max(bounds.extents.y, Mathf.Max(bounds.extents.x, bounds.extents.z) * ClothesHeight / ClothesWidth) * 1.05f;
            float far = half / Mathf.Tan(camera.fieldOfView * 0.5f * Mathf.Deg2Rad) + bounds.extents.magnitude;
            holder.transform.position = bounds.center + front * far;
            holder.transform.rotation = Quaternion.LookRotation(-front, Vector3.up);
            target = RenderTexture.GetTemporary(ClothesWidth * 2, ClothesHeight * 2, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.Default, 4);
            camera.targetTexture = target;
            camera.Render();
            RenderTexture.active = target;
            image = new Texture2D(ClothesWidth * 2, ClothesHeight * 2, TextureFormat.RGB24, false);
            image.ReadPixels(new Rect(0, 0, ClothesWidth * 2, ClothesHeight * 2), 0, 0);
            image.Apply();
            camera.targetTexture = null;
            return image.EncodeToPNG();
        }
        catch (Exception error)
        {
            Logger.LogWarning("No picture of the clothes: " + error.Message);
            return null;
        }
        finally
        {
            RenderTexture.active = active;
            foreach (Renderer renderer in hidden) if (renderer != null) renderer.enabled = true;
            if (target != null) RenderTexture.ReleaseTemporary(target);
            if (image != null) Destroy(image);
            if (holder != null) Destroy(holder);
        }
    }
}
