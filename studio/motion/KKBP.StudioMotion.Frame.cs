using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using HarmonyLib;
using UnityEngine;
using UnityEngine.UI;

// EXPORT FRAME: only the instant on screen (pose + face) of every character, with KKBridge's own
// exporter, so Blender reads it like any "Export Timeline to VMD" take (one frame long).
// KKBridge's export always rewinds Timeline to 0 and plays it to the end, and needs a Timeline.
// While frameMode is on, the patches below make it record the current instant once instead:
// no Stop, no Seek, no Play, and Timeline is not forced to re-apply its keys over a hand-made pose.
public sealed partial class StudioMotion
{
    private const string FrameButtonLabel = "EXPORT FRAME";
    private const string FrameSubfolder = "fotograma";
    private static bool frameMode;
    private static float frameTime;
    private Text frameButtonText;
    private bool framePatched;
    private string exportSubfolder;

    private static Type faceCapture;
    private static FieldInfo faceTimingActive, facePreviousTimeScale, faceNextFrame, faceByCharacter, faceById;

    private RectTransform AddFrameButton(Component instance, RectTransform above, Color color, Color textColor)
    {
        Vector2 position = above.anchoredPosition - new Vector2(0f, above.sizeDelta.y + 6f);
        GameObject button = (GameObject)createPanelButton.Invoke(instance, new object[]
        {
            "ExportFrameButton", above.parent, FrameButtonLabel, position, color, textColor, UserButton(StartFrameExport)
        });
        frameButtonText = button.GetComponentInChildren<Text>();
        return (RectTransform)button.transform;
    }

    // KKBridge's panel is 200 px tall: grow it downwards so the new button fits.
    private static void FitPanel(RectTransform button)
    {
        RectTransform inner = button.parent as RectTransform;
        RectTransform border = inner != null ? inner.parent as RectTransform : null;
        if (inner == null || border == null) return;
        Vector3[] corners = new Vector3[4];
        button.GetWorldCorners(corners);
        float buttonBottom = corners[0].y;
        inner.GetWorldCorners(corners);
        float scale = Mathf.Abs(inner.lossyScale.y) > 1e-6f ? Mathf.Abs(inner.lossyScale.y) : 1f;
        float grow = (corners[0].y - buttonBottom) / scale + 8f;
        if (grow <= 0f) return;
        // The top edge stays put by moving the pivot, not the position: KKBridge saves anchoredPosition when
        // the panel closes, so shifting it made the panel sink 40 px per opening until it left the screen.
        float above = border.rect.height * (1f - border.pivot.y);
        border.sizeDelta += new Vector2(0f, grow);
        border.pivot = new Vector2(border.pivot.x, 1f - above / border.rect.height);
        inner.sizeDelta += new Vector2(0f, grow);
        // Children anchored to the middle would slide down with the centre: keep them where they were.
        float shift = grow * 0.5f;
        foreach (Transform child in inner)
        {
            RectTransform rect = child as RectTransform;
            if (rect == null) continue;
            if (Mathf.Approximately(rect.anchorMin.y, 0.5f) && Mathf.Approximately(rect.anchorMax.y, 0.5f))
                rect.anchoredPosition += new Vector2(0f, shift);
        }
        KeepOnScreen(border);
    }

    // The canvas is a screen overlay, so world corners are pixels.
    private static void KeepOnScreen(RectTransform panel)
    {
        Vector3[] corners = new Vector3[4];
        panel.GetWorldCorners(corners);
        Vector3 move = Vector3.zero;
        if (corners[2].x > Screen.width) move.x = Screen.width - corners[2].x;
        if (corners[0].x + move.x < 0f) move.x = -corners[0].x;
        if (corners[0].y < 0f) move.y = -corners[0].y;
        if (corners[2].y + move.y > Screen.height) move.y = Screen.height - corners[2].y;   // title bar wins
        panel.position += move;
    }

    private void UpdateFrameButton()
    {
        if (frameButtonText != null) frameButtonText.text = frameMode ? "EXPORTING FRAME..." : FrameButtonLabel;
    }

    private void StartFrameExport()
    {
        StartFrameExport(FrameSubfolder);
    }

    // subfolder: "fotograma" for the button; EXPORT ALL (scene without Timeline) puts the frame in the scene folder.
    private bool StartFrameExport(string subfolder)
    {
        if (writer != null || exportingScene || exportingCard || frameMode || IsVmdExporting())
        {
            SetStatus("An export is already running.");
            return false;
        }
        if (!framePatched)
        {
            SetStatus("EXPORT FRAME is not available with this version of KKBridge (see the BepInEx log).");
            return false;
        }
        try
        {
            Type timeline = Type.GetType("Timeline.Timeline, Timeline", true);
            frameTime = Convert.ToSingle(timeline.GetProperty("playbackTime", BindingFlags.Public | BindingFlags.Static).GetValue(null, null));
            if (float.IsNaN(frameTime) || float.IsInfinity(frameTime) || frameTime < 0f) frameTime = 0f;

            MethodInfo start = bridge.GetType().GetMethod("ExportTimelineAnimation_Coroutine", InstanceMembers);
            frameMode = true;
            exportSubfolder = subfolder;
            UpdateFrameButton();
            // Goes through BeforeStartVmd like KKBridge's own button, so the files move to the scene folder.
            allStartingVmd = exportingAll;
            IEnumerator export = (IEnumerator)start.Invoke(bridge, null);
            ((MonoBehaviour)bridge).StartCoroutine(export);
            allStartingVmd = false;
            // StartCoroutine runs the first step now: if KKBridge is not exporting, it refused.
            if (!IsVmdExporting())
            {
                frameMode = false;
                exportSubfolder = null;
                UpdateFrameButton();
                SetStatus("KKBridge did not export the frame (no characters?). See the BepInEx log.");
                return false;
            }
            SetStatus("Exporting the current frame (pose + face)…");
            return true;
        }
        catch (Exception error)
        {
            frameMode = false;
            exportSubfolder = null;
            allStartingVmd = false;
            UpdateFrameButton();
            SetStatus("The frame could not be exported: " + error.Message);
            Logger.LogError(error);
            return false;
        }
    }

    // Called every Update: frame mode ends when KKBridge's coroutine has finished.
    private void WatchFrameExport()
    {
        if (!frameMode || IsVmdExporting()) return;
        frameMode = false;
        // Without "Folder per scene" nothing consumes the subfolder: drop it so the next VMD export is normal.
        if (!exportPending) exportSubfolder = null;
        UpdateFrameButton();
    }

    // Called once from PatchKKBridge, before any export runs: Mono inlines these small KKBridge methods into the
    // export coroutine when it is compiled, and a patch applied after that would never be seen.
    private void PatchFrameMode(Type kkbridge)
    {
        if (framePatched) return;
        Type compatibility = kkbridge.Assembly.GetType("KKBridge.Compatibility.TimelineCompatibility", true);
        faceCapture = kkbridge.Assembly.GetType("KKBridgeFix.ExactFaceCapture", false);      // KKBP Plus builds it inside KKBridge.dll
        foreach (AssemblyName reference in kkbridge.Assembly.GetReferencedAssemblies())
            if (faceCapture == null && reference.Name == "KKBridge.FaceCapture")
                faceCapture = Assembly.Load(reference).GetType("KKBridgeFix.ExactFaceCapture", true);
        if (faceCapture == null) throw new MissingMemberException("KKBridge does not use KKBridge.FaceCapture: the modified bridge is missing.");
        faceTimingActive = AccessTools.Field(faceCapture, "TimingActive");
        facePreviousTimeScale = AccessTools.Field(faceCapture, "PreviousTimeScale");
        faceNextFrame = AccessTools.Field(faceCapture, "NextFrame");
        faceByCharacter = AccessTools.Field(faceCapture, "ByCharacter");
        faceById = AccessTools.Field(faceCapture, "ById");
        if (faceTimingActive == null || facePreviousTimeScale == null || faceNextFrame == null || faceByCharacter == null || faceById == null)
            throw new MissingMemberException("This version of KKBridge.FaceCapture cannot export a single frame.");

        Patch(compatibility, "GetDuration", null, "AfterGetDuration");
        Patch(compatibility, "GetIsPlaying", "FrameIsPlaying", null);
        Patch(compatibility, "GetPlaybackTime", "FramePlaybackTime", null);
        Patch(compatibility, "Play", "FrameSkip", null);
        Patch(faceCapture, "Begin", "FrameFaceBegin", null);
        Patch(faceCapture, "PrepareFrame", "FrameSkip", null);
        Patch(faceCapture, "End", "FrameFaceEnd", null);
        framePatched = true;
    }

    private void Patch(Type type, string method, string prefix, string postfix)
    {
        MethodInfo target = type.GetMethod(method, StaticMembers, null, Type.EmptyTypes, null);
        if (target == null) throw new MissingMethodException(type.FullName, method);
        harmony.Patch(target,
            prefix: prefix == null ? null : new HarmonyMethod(typeof(StudioMotion), prefix, null),
            postfix: postfix == null ? null : new HarmonyMethod(typeof(StudioMotion), postfix, null));
    }

    // No Timeline (or an empty one) is fine for a single frame.
    private static void AfterGetDuration(ref float __result)
    {
        if (frameMode && !(__result > 0f)) __result = 1f / 30f;
    }

    // "Already playing": KKBridge then does not press Play.
    private static bool FrameIsPlaying(ref bool __result)
    {
        if (!frameMode) return true;
        __result = true;
        return false;
    }

    // The same time every frame: KKBridge records the first one and then stops ("pause detected").
    private static bool FramePlaybackTime(ref float __result)
    {
        if (!frameMode) return true;
        __result = frameTime;
        return false;
    }

    private static bool FrameSkip()
    {
        return !frameMode;
    }

    // ExactFaceCapture.Begin stops Timeline (back to 0) and forces it to re-apply its keys every frame.
    private static bool FrameFaceBegin()
    {
        if (!frameMode) return true;
        if ((bool)faceTimingActive.GetValue(null)) FrameFaceEnd();
        facePreviousTimeScale.SetValue(null, Time.timeScale);
        faceNextFrame.SetValue(null, 0u);
        ((IDictionary)faceByCharacter.GetValue(null)).Clear();
        ((IDictionary)faceById.GetValue(null)).Clear();
        faceTimingActive.SetValue(null, true);
        return false;
    }

    // Its End seeks Timeline back: nothing to restore here.
    private static bool FrameFaceEnd()
    {
        if (!frameMode) return true;
        if (!(bool)faceTimingActive.GetValue(null)) return false;
        faceTimingActive.SetValue(null, false);
        Time.timeScale = (float)facePreviousTimeScale.GetValue(null);
        return false;
    }
}
