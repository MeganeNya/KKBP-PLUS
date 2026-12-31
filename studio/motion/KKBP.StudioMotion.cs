using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Configuration;
using UnityEngine;

[BepInPlugin("codex.kkbp.studiomotion", "KKBP Studio Motion", "1.16.1")]
[BepInProcess("CharaStudio")]
[BepInDependency("com.rintrint.kkbridge", BepInDependency.DependencyFlags.SoftDependency)]
public sealed partial class StudioMotion : BaseUnityPlugin
{
    private MotionFile writer;
    private ConfigEntry<KeyboardShortcut> hotkey;
    private ConfigEntry<int> fps;
    private string path;
    private string status;
    private float statusUntil;
    private int previousCaptureRate;
    private float previousTimeScale;

    private void Awake()
    {
        hotkey = Config.Bind("Capture", "Hotkey",
            new KeyboardShortcut(KeyCode.F8, KeyCode.LeftControl, KeyCode.LeftShift));
        fps = Config.Bind("Capture", "FPS", 24);
        BindSceneFolders();
        BindExportAll();
        BindCards();
        PatchKKBridge();
    }

    private void Update()
    {
        WatchVmdExport();
        WatchFrameExport();
        WatchCards();
        if (!hotkey.Value.IsDown()) return;
        if (capturingTimeline || exportingScene || exportingAll || IsVmdExporting()) return;
        if (writer != null)
            Finish();
        else
            StartCoroutine(Capture(false));
    }

    private static object GetMember(object owner, string name)
    {
        if (owner == null) return null;
        const BindingFlags flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
        Type type = owner.GetType();
        FieldInfo field = type.GetField(name, flags);
        if (field != null) return field.GetValue(owner);
        PropertyInfo property = type.GetProperty(name, flags);
        return property == null ? null : property.GetValue(owner, null);
    }

    private static Component FindCharacter()
    {
        Type studioType = Type.GetType("Studio.Studio, Assembly-CSharp");
        Type charType = Type.GetType("ChaControl, Assembly-CSharp");
        if (studioType == null || charType == null) return null;
        object studio = UnityEngine.Object.FindObjectOfType(studioType);
        IDictionary objects = GetMember(studio, "dicInfo") as IDictionary;
        object tree = GetMember(studio, "treeNodeCtrl");
        IEnumerable selection = GetMember(tree, "selectNodes") as IEnumerable;
        if (selection != null && objects != null)
        {
            Component selected = null;
            foreach (object node in selection)
            {
                if (node == null || !objects.Contains(node)) continue;
                Component character = GetMember(objects[node], "charInfo") as Component;
                if (character == null) continue;
                if (selected != null && selected != character) return null;
                selected = character;
            }
            if (selected != null) return selected;
        }

        object singleNode = GetMember(tree, "selectNode");
        if (singleNode != null && objects != null && objects.Contains(singleNode))
        {
            Component character = GetMember(objects[singleNode], "charInfo") as Component;
            if (character != null) return character;
        }
        UnityEngine.Object[] sceneCharacters = UnityEngine.Object.FindObjectsOfType(charType);
        return sceneCharacters.Length == 1 ? sceneCharacters[0] as Component : null;
    }

    private IEnumerator Capture(bool exportTimeline)
    {
        return Capture(exportTimeline, null, null, 0);
    }

    // character, target (the .kkmotion path) and rate are given by EXPORT ALL; null/0 = the usual ones.
    private IEnumerator Capture(bool exportTimeline, Component character, string target, int captureRate)
    {
        float duration = 0f;
        try
        {
            if (character == null) character = FindCharacter();
            if (character == null) throw new InvalidOperationException("Select a character in Workspace.");
            capturePreview = target == null ? Preview(true) : null;   // EXPORT ALL has the picture of the scene
            if (exportTimeline)
            {
                duration = GetTimelineDuration();
                stopTimeline();
            }
            if (target != null)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                path = target;
            }
            else
            {
                string folder = Path.Combine(Paths.GameRootPath, "UserData/Studio/KKBP_Physics");
                Directory.CreateDirectory(folder);
                ChaControl chara = character as ChaControl ?? character.GetComponentInChildren<ChaControl>(true);
                string who = chara == null || chara.chaFile == null ? "" : chara.chaFile.parameter.fullname.Trim();
                path = Path.Combine(folder, DateTime.Now.ToString("yyyyMMdd_HHmmss_fff")
                    + (who.Length > 0 ? "_" + SafeFolderName(who) : "") + ".kkmotion");
            }
            int rate = Math.Max(1, Math.Min(120, captureRate > 0 ? captureRate : fps.Value));
            previousCaptureRate = Time.captureFramerate;
            writer = new MotionFile(character, path, rate);
            Time.captureFramerate = rate;
            capturingTimeline = exportTimeline;
            // Timeline runs on Studio's scaled time: with a time scale of 1.25 the capture went 1.25 times faster than the take
            previousTimeScale = Time.timeScale;
            if (exportTimeline) Time.timeScale = 1f;
            UpdatePhysicsButton();
        }
        catch (Exception error)
        {
            Fail(error);
        }

        var end = new WaitForEndOfFrame();
        MotionFile capture = writer;
        float previousTime = -1f;
        if (capture != null && exportTimeline)
        {
            // Two seconds at rest at time zero (game time: captureFramerate is set): the physics settle on the
            // first pose as Studio shows it stopped there. A single frame recorded the swing of the jump from
            // wherever Timeline was to its first pose.
            for (int i = 0; i < 2 * Math.Max(1, Time.captureFramerate) && capture == writer; i++)
                yield return null;
        }
        while (capture != null && capture == writer)
        {
            yield return end;
            if (capture != writer) yield break;
            try
            {
                float time = exportTimeline ? getPlaybackTime() : 0f;
                if (exportTimeline && writer.frames != 0 &&
                    (!getIsPlaying() || time <= previousTime || time >= duration))
                {
                    Finish();
                    break;
                }

                writer.WriteFrame();
                previousTime = time;
                if (exportTimeline && writer.frames == 1)
                    playTimeline();
                else if (!exportTimeline && writer.frames >= 3600)
                    Finish();
            }
            catch (Exception error)
            {
                Fail(error);
            }
        }
    }

    private void Finish()
    {
        try
        {
            int frames = writer.frames;
            writer.Finish();
            Time.captureFramerate = previousCaptureRate;
            if (frames > 0) SaveCapturePreview();
            writer = null;
            EndTimelineCapture();
            SetStatus(frames == 0 ? "No frames captured." : "KKBP saved " + frames + " frames: " + path);
        }
        catch (Exception error)
        {
            Fail(error);
        }
    }

    private void Fail(Exception error)
    {
        if (writer != null)
        {
            MotionFile failedWriter = writer;
            writer = null;
            Time.captureFramerate = previousCaptureRate;
            try
            {
                failedWriter.Discard();
            }
            catch (Exception cleanupError)
            {
                Logger.LogError(cleanupError);
            }
        }
        EndTimelineCapture();
        SetStatus(error.Message);
        Logger.LogError(error);
    }

    private void SetStatus(string message)
    {
        status = message;
        statusUntil = Time.realtimeSinceStartup + 8f;
        Logger.LogInfo(message);
    }

    private void OnGUI()
    {
        if (writer != null)
        {
            string hint = capturingTimeline ? "" : " · Ctrl+Shift+F8 to finish";
            GUI.Box(new Rect(12, Screen.height - 62, 390, 32), "KKBP · Recording " + writer.frames + " frames" + hint);
        }
        else if (Time.realtimeSinceStartup < statusUntil)
            GUI.Box(new Rect(12, Screen.height - 62, Math.Min(Screen.width - 24, 950), 32), status);
    }

    private void OnDestroy()
    {
        if (writer != null) Finish();
        EndExportAll();
        UnpatchKKBridge();
    }
}
