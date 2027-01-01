// The maps of the user's CharaStudio for the scenery library of the KKBP Plus launcher: their list, and each ticked one loaded
// alone in an empty scene and exported by KKBP Studio Motion (its EXPORT SCENE), with its picture.
//
//   maps.json      [[id, name, name in the game], ...] (Studio)      go-maps.json   the ones the user ticked (launcher)
//   map-pictures/  <id>.jpg, the small picture that the game or its mod has of each map; done.txt when there are no more
//   maps/<id>/     escena.json, mallas.bin, texturas/, preview.png   maps/done.json the ones that came out, and why not the others
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using UnityEngine;

public sealed partial class StudioPoses
{
    [Serializable]
    sealed class GoMaps { public string maps = ""; }        // "id|id|..."

    static List<KeyValuePair<int, string>> Maps(bool translate)
    {
        return Singleton<Studio.Info>.Instance.dicMapLoadInfo.Where(m => m.Value != null).OrderBy(m => m.Key)
            .Select(m => new KeyValuePair<int, string>(m.Key, Translated(m.Value.name, translate))).ToList();
    }

    static void WriteMaps(List<KeyValuePair<int, string>> maps)
    {
        var info = Singleton<Studio.Info>.Instance.dicMapLoadInfo;
        File.WriteAllText(JobPath("maps.json"), "[" + string.Join(",\n", maps.Select(m =>
            "[" + m.Key + "," + Json(m.Value) + "," + Json(info[m.Key].name) + "]").ToArray()) + "]", new UTF8Encoding(false));
    }

    bool _picturing;

    // The game has a picture of each map for its own menus, and most mods too: the bundle and the name are in its list of maps.
    // A map of CharaStudio is found in that list by its bundle and its scene: the name of the scene alone repeats in some.
    IEnumerator WriteMapPictures(List<KeyValuePair<int, string>> maps)
    {
        string folder = JobPath("map-pictures");
        var lists = new List<string>();
        var infos = new Dictionary<string, MapInfo.Param>();
        try
        {
            Directory.CreateDirectory(folder);
            lists = CommonLib.GetAssetBundleNameListFromPath("map/list/mapinfo/", true);
        }
        catch (Exception e) { Logger.LogWarning("No pictures of the maps: " + e.Message); }
        float pause = Time.realtimeSinceStartup;
        foreach (string list in lists)
        {
            if (Cancelled || File.Exists(JobPath("go-maps.json"))) break;
            try
            {
                var loaded = AssetBundleManager.LoadAllAsset(list, typeof(MapInfo), null);
                if (loaded != null && !loaded.IsEmpty())
                    foreach (var info in loaded.GetAllAssets<MapInfo>())
                        foreach (var map in info.param)
                            if (!string.IsNullOrEmpty(map.ThumbnailAsset) && map.AssetName != null) infos[(map.AssetBundleName + "|" + map.AssetName).ToLower()] = map;
                AssetBundleManager.UnloadAssetBundle(list, false, null, false);
            }
            catch (Exception e) { Logger.LogWarning("The list of maps " + list + " could not be read: " + e.Message); }
            if (Time.realtimeSinceStartup - pause > 0.02f) { yield return null; pause = Time.realtimeSinceStartup; }
        }
        var all = Singleton<Studio.Info>.Instance.dicMapLoadInfo;
        foreach (var map in maps)
        {
            if (Cancelled || File.Exists(JobPath("go-maps.json"))) break;
            MapInfo.Param info;
            if (!infos.TryGetValue((all[map.Key].bundlePath + "|" + all[map.Key].fileName).ToLower(), out info)) continue;
            try
            {
                var loaded = AssetBundleManager.LoadAsset(info.ThumbnailBundle, info.ThumbnailAsset, typeof(Sprite), null);
                var sprite = loaded == null ? null : loaded.GetAsset<Sprite>();
                AssetBundleManager.UnloadAssetBundle(info.ThumbnailBundle, false, null, false);
                if (sprite != null && sprite.texture != null)
                {
                    string temp = Path.Combine(folder, "picture.tmp");
                    File.WriteAllBytes(temp, SmallPicture(sprite));
                    File.Move(temp, Path.Combine(folder, map.Key + ".jpg"));    // the launcher never sees it half written
                }
            }
            catch (Exception e) { Logger.LogWarning("No picture of the map " + map.Value + ": " + e.Message); }
            if (Time.realtimeSinceStartup - pause > 0.02f) { yield return null; pause = Time.realtimeSinceStartup; }
        }
        try { File.WriteAllText(Path.Combine(folder, "done.txt"), ""); }
        catch (Exception) { }       // the job is over and its folder is not there
        _picturing = false;
    }

    // Through the graphics card: the textures of the game cannot be read directly.
    static byte[] SmallPicture(Sprite sprite)
    {
        Texture2D texture = sprite.texture, image = null;
        Rect part = sprite.rect;
        float scale = Mathf.Min(1f, 320f / part.width);
        int width = Mathf.Max(1, (int)(part.width * scale)), height = Mathf.Max(1, (int)(part.height * scale));
        RenderTexture active = RenderTexture.active, target = RenderTexture.GetTemporary(Mathf.CeilToInt(texture.width * scale), Mathf.CeilToInt(texture.height * scale), 0,
                                                                                         RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
        try
        {
            Graphics.Blit(texture, target);
            RenderTexture.active = target;
            image = new Texture2D(width, height, TextureFormat.RGB24, false);
            image.ReadPixels(new Rect((int)(part.x * scale), (int)(part.y * scale), width, height), 0, 0);
            image.Apply();
            return image.EncodeToJPG(88);
        }
        finally
        {
            RenderTexture.active = active;
            RenderTexture.ReleaseTemporary(target);
            if (image != null) Destroy(image);
        }
    }

    // The scenery export is in the other plugin. It is looked up when it is needed: the poses work without it.
    static MethodInfo SceneryExport(out Type job)
    {
        Type type = Type.GetType("KKBPSceneExport, KKBP.StudioMotion");
        job = type == null ? null : type.GetNestedType("Job", BindingFlags.Public | BindingFlags.NonPublic);
        var method = job == null ? null : type.GetMethod("Export", BindingFlags.Public | BindingFlags.Static, null, new[] { typeof(string), job }, null);
        if (method == null) throw new InvalidOperationException("KKBP Studio Motion is not installed, or it is an old version.");
        return method;
    }

    IEnumerator ExportMaps(List<KeyValuePair<int, string>> maps)
    {
        Type jobType;
        MethodInfo method = SceneryExport(out jobType);
        var studio = Singleton<Studio.Studio>.Instance;
        var good = new List<string>();
        var bad = new List<string>();
        studio.InitScene(false);            // the scene only has the character of the pictures
        for (int i = 0; i < 10; i++) yield return null;
        for (int number = 0; number < maps.Count && !Cancelled; number++)
        {
            int id = maps[number].Key;
            string name = maps[number].Value, error = null, folder = JobPath("maps/" + id);
            State("maps", number, maps.Count, name);
            try { studio.AddMap(id, true, false, true); }
            catch (Exception e) { error = e.Message; }
            float limit = Time.realtimeSinceStartup + 120f;
            var map = Singleton<Studio.Map>.Instance;
            while (error == null && (map.isLoading || map.no != id || map.mapRoot == null || studio.sceneInfo.map != id) && !Cancelled)
            {
                if (Time.realtimeSinceStartup > limit) error = "it did not load";
                yield return null;
            }
            yield return new WaitForSeconds(0.7f);      // its lights, its probe and its sky
            yield return new WaitForEndOfFrame();
            if (error == null && !Cancelled)
            {
                IEnumerator export = null;
                byte[] picture = MapPicture();
                try { export = (IEnumerator)method.Invoke(null, new[] { folder, Activator.CreateInstance(jobType) }); }
                catch (Exception e) { error = (e.InnerException ?? e).Message; }
                while (export != null)
                {
                    bool more;
                    try { more = export.MoveNext(); }
                    catch (Exception e) { error = e.Message; break; }
                    if (!more) break;
                    yield return export.Current;
                }
                if (error == null && picture != null) File.WriteAllBytes(Path.Combine(folder, "preview.png"), picture);
            }
            if (Cancelled) break;
            if (error == null) good.Add(id.ToString());
            else { Logger.LogWarning("Map " + id + " (" + name + "): " + error); bad.Add("[" + id + "," + Json(error) + "]"); }
            yield return Resources.UnloadUnusedAssets();
            GC.Collect();
        }
        if (!Cancelled)
            File.WriteAllText(JobPath("maps/done.json"), "{\"good\":[" + string.Join(",", good.ToArray()) + "],\"bad\":[" + string.Join(",", bad.ToArray()) + "]}", new UTF8Encoding(false));
    }

    // What Studio's camera sees, without the interface. Without a picture the map is made all the same.
    byte[] MapPicture()
    {
        Camera camera = Camera.main;
        if (camera == null) return null;
        RenderTexture before = camera.targetTexture, active = RenderTexture.active, target = RenderTexture.GetTemporary(512, 512, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.Default, 4);
        Texture2D image = null;
        try
        {
            camera.targetTexture = target;
            camera.Render();
            RenderTexture.active = target;
            image = new Texture2D(512, 512, TextureFormat.RGB24, false);
            image.ReadPixels(new Rect(0, 0, 512, 512), 0, 0);
            image.Apply();
            return image.EncodeToPNG();
        }
        catch (Exception e) { Logger.LogWarning("No picture of the map: " + e.Message); return null; }
        finally
        {
            camera.targetTexture = before;
            RenderTexture.active = active;
            RenderTexture.ReleaseTemporary(target);
            if (image != null) Destroy(image);
        }
    }
}
