// The maps of the user's CharaStudio for the scenery library of the KKBP Plus launcher: their list, and each ticked one loaded
// alone in an empty scene and exported by KKBP Studio Motion (its EXPORT SCENE), with its picture.
//
//   maps.json      [[id, name, name in the game], ...] (Studio)      go-maps.json   the ones the user ticked (launcher)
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
        studio.InitScene(false);            // CharaStudio was opened for this job: the scene only has the character of the pictures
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
