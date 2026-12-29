using System;
using System.Collections;
using System.IO;
using UnityEngine;
using UnityEngine.UI;

// EXPORT SCENE: the map, free items, lights, camera and its effects, for Blender
// (KKBridge > KKBridge scene > Import scene, with "Import scenery").
public sealed partial class StudioMotion
{
    private const string SceneButtonLabel = "EXPORT SCENE";
    private Text sceneButtonText;
    private bool exportingScene;

    private RectTransform AddSceneButton(Component instance, RectTransform above, Color color, Color textColor)
    {
        Vector2 position = above.anchoredPosition - new Vector2(0f, above.sizeDelta.y + 6f);
        GameObject button = (GameObject)createPanelButton.Invoke(instance, new object[]
        {
            "ExportSceneButton", above.parent, SceneButtonLabel, position, color, textColor, UserButton(StartSceneExport)
        });
        sceneButtonText = button.GetComponentInChildren<Text>();
        return (RectTransform)button.transform;
    }

    private void StartSceneExport()
    {
        if (exportingScene || exportingCard || writer != null || IsVmdExporting())
        {
            SetStatus("An export is already running.");
            return;
        }
        StartCoroutine(ExportScene());
    }

    private IEnumerator ExportScene()
    {
        exportingScene = true;
        if (sceneButtonText != null) sceneButtonText.text = "EXPORTING SCENE...";
        SetStatus("Exporting the scenery (the game stays still for a few seconds)…");
        yield return null;
        yield return new WaitForEndOfFrame();   // draw the message before the export blocks the game for a moment
        byte[] preview = Preview(false);
        var job = new KKBPSceneExport.Job();
        OnePass pass = onePass;
        if (pass != null)
        {
            job.together = (substeps, frames, sample) => RunOnePass(pass, substeps, frames, sample);
            job.togetherError = () => pass.error;
        }
        IEnumerator export = null;
        string folder = null;
        Exception failure = null;
        float started = Time.realtimeSinceStartup;
        try
        {
            string output = OutputDirectory();
            if (String.IsNullOrEmpty(output) || !Directory.Exists(output))
                throw new DirectoryNotFoundException("KKBridge's output folder does not exist: " + output);
            string name = SceneFolderName();
            folder = Path.Combine(Path.Combine(output, name), "escenario");
            export = KKBPSceneExport.Export(folder, job);
        }
        catch (Exception error)
        {
            failure = error;
        }
        // Timeline's animation is played frame by frame: the export runs over many frames
        string shown = null;
        while (export != null)
        {
            bool more;
            try { more = export.MoveNext(); }
            catch (Exception error)
            {
                failure = error;
                break;
            }
            if (!more) break;
            if (job.message != null && job.message != shown)
            {
                shown = job.message;
                SetStatus(shown);
            }
            yield return export.Current;
        }
        if (failure != null)
        {
            SetStatus("The scenery could not be exported: " + failure.Message);
            Logger.LogError(failure);
        }
        else
        {
            SavePreview(folder, preview);
            SetStatus("Scenery exported in " + (Time.realtimeSinceStartup - started).ToString("0") + " s (" + job.summary + "): " + folder);
        }
        exportingScene = false;
        if (sceneButtonText != null) sceneButtonText.text = SceneButtonLabel;
    }
}
