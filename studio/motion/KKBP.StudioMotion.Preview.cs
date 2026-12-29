using System;
using System.Collections.Generic;
using System.IO;
using Studio;
using UnityEngine;

// preview.png: one small picture of what Studio shows, next to what each export writes.
public sealed partial class StudioMotion
{
    private const string PreviewName = "preview.png";
    private byte[] takePreview, capturePreview;

    // Studio's camera without the interface. A failed preview never stops an export: it returns null.
    private byte[] Preview(bool withCharacters)
    {
        Camera camera = Camera.main;
        if (camera == null) return null;
        var hidden = new List<Renderer>();
        RenderTexture previousTarget = camera.targetTexture, previousActive = RenderTexture.active, target = null;
        Texture2D image = null;
        try
        {
            if (!withCharacters) HideCharacters(hidden);
            int width = 640, height = Mathf.Clamp(width * Screen.height / Mathf.Max(1, Screen.width), 180, 1280);
            target = RenderTexture.GetTemporary(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.Default, 4);
            camera.targetTexture = target;
            camera.Render();
            RenderTexture.active = target;
            image = new Texture2D(width, height, TextureFormat.RGB24, false);
            image.ReadPixels(new Rect(0, 0, width, height), 0, 0);
            image.Apply();
            return image.EncodeToPNG();
        }
        catch (Exception error)
        {
            Logger.LogWarning("No preview: " + error.Message);
            return null;
        }
        finally
        {
            camera.targetTexture = previousTarget;
            RenderTexture.active = previousActive;
            foreach (Renderer renderer in hidden) renderer.enabled = true;
            if (target != null) RenderTexture.ReleaseTemporary(target);
            if (image != null) Destroy(image);
        }
    }

    // EXPORT SCENE leaves characters out but keeps the Studio items attached to them.
    private static void HideCharacters(List<Renderer> hidden)
    {
        var items = new HashSet<Renderer>();
        var objects = new List<ObjectCtrlInfo>(Studio.Studio.Instance.dicObjectCtrl.Values);
        foreach (ObjectCtrlInfo info in objects)
        {
            OCIItem item = info as OCIItem;
            if (item != null && item.objectItem != null)
                items.UnionWith(item.objectItem.GetComponentsInChildren<Renderer>(true));
        }
        foreach (ObjectCtrlInfo info in objects)
        {
            OCIChar chara = info as OCIChar;
            if (chara == null || chara.charInfo == null) continue;
            foreach (Renderer renderer in chara.charInfo.GetComponentsInChildren<Renderer>(true))
            {
                if (!renderer.enabled || items.Contains(renderer)) continue;
                renderer.enabled = false;
                hidden.Add(renderer);
            }
        }
    }

    // The picture of an EXPORT PHYSICS, beside its .kkmotion: Blender shows it to choose the capture.
    private void SaveCapturePreview()
    {
        byte[] png = capturePreview;
        capturePreview = null;
        if (png == null) return;
        try { File.WriteAllBytes(Path.ChangeExtension(path, ".png"), png); }
        catch (Exception error) { Logger.LogWarning("The preview could not be saved: " + error.Message); }
    }

    private void SavePreview(string folder, byte[] png)
    {
        if (png == null) return;
        try { File.WriteAllBytes(Path.Combine(folder, PreviewName), png); }
        catch (Exception error) { Logger.LogWarning("The preview could not be saved: " + error.Message); }
    }
}
