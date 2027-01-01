using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using HarmonyLib;
using UnityEngine;
using UnityEngine.UI;

public sealed partial class StudioMotion
{
    private const string PhysicsButtonLabel = "EXPORT PHYSICS";
    private const BindingFlags InstanceMembers = BindingFlags.Instance | BindingFlags.NonPublic;
    private const BindingFlags StaticMembers = BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;
    private static StudioMotion plugin;

    private Harmony harmony;
    private MethodInfo createPanelButton;
    private FieldInfo vmdExporting;
    private Component bridge;
    private Text physicsButtonText;
    private bool capturingTimeline;
    private Func<float> getPlaybackTime;
    private Func<bool> getIsPlaying;
    private Action playTimeline;
    private Action pauseTimeline;
    private Action stopTimeline;

    // Timeline can retain a node after Studio has destroyed its UI. Do not
    // swallow errors from visibility callbacks or from other Timeline tracks.
    private bool reportedMissingIcon;

    private static bool CapturingVisibility()
    {
        return plugin != null && (plugin.exportingScene || plugin.exportingAll ||
            plugin.capturingTimeline || plugin.exportPending || plugin.IsVmdExporting());
    }

    private static void ReportMissingIcon()
    {
        if (plugin.reportedMissingIcon) return;
        plugin.reportedMissingIcon = true;
        plugin.Logger.LogWarning("Timeline: visibility node or icon removed. The capture goes on.");
    }

    private static bool ExistingVisibilityNode(Studio.TreeNodeObject __instance)
    {
        if (__instance != null || !CapturingVisibility()) return true;
        ReportMissingIcon();
        return false;
    }

    // Keep m_Visible, onVisible and SetVisibleChild intact. Only guard
    // the UI write that can throw in Graphic.SetAllDirty.
    public static void WriteVisibilityIcon(Image image, Sprite sprite)
    {
        if (!CapturingVisibility()) { image.sprite = sprite; return; }
        if (image != null)
        {
            try { image.sprite = sprite; return; }
            catch (MissingReferenceException) { }
            catch (NullReferenceException) { }
        }
        ReportMissingIcon();
    }

    private static IEnumerable<CodeInstruction> GuardVisibilityIcon(IEnumerable<CodeInstruction> instructions)
    {
        MethodInfo setter = typeof(Image).GetProperty("sprite").GetSetMethod();
        foreach (CodeInstruction code in instructions)
        {
            if (setter.Equals(code.operand))
            {
                code.opcode = System.Reflection.Emit.OpCodes.Call;
                code.operand = typeof(StudioMotion).GetMethod("WriteVisibilityIcon");
            }
            yield return code;
        }
    }

    private void PatchKKBridge()
    {
        Type type = Type.GetType("KKBridge.KKBridgePlugin, KKBridge");
        if (type == null) return;

        try
        {
            MethodInfo createPanel = type.GetMethod("CreateUIPanel", InstanceMembers);
            MethodInfo startVmd = type.GetMethod("ExportTimelineAnimation_Coroutine", InstanceMembers);
            createPanelButton = type.GetMethod("CreateUIPanelButton", InstanceMembers);
            vmdExporting = type.GetField("_isExporting", InstanceMembers);
            if (createPanel == null || startVmd == null || createPanelButton == null || vmdExporting == null)
                throw new MissingMemberException("This version of KKBridge does not allow adding EXPORT PHYSICS.");

            plugin = this;
            harmony = new Harmony("codex.kkbp.studiomotion");
            harmony.Patch(createPanel, postfix: new HarmonyMethod(typeof(StudioMotion), "AfterCreatePanel", null));
            harmony.Patch(startVmd, prefix: new HarmonyMethod(typeof(StudioMotion), "BeforeStartVmd", null));
        }
        catch (Exception error)
        {
            UnpatchKKBridge();
            Logger.LogError(error);
            return;
        }

        try
        {
            MethodInfo visibility = AccessTools.Method(typeof(Studio.TreeNodeObject), "SetVisible", new[] { typeof(bool) });
            if (visibility == null) throw new MissingMethodException("TreeNodeObject.SetVisible");
            harmony.Patch(visibility, prefix: new HarmonyMethod(typeof(StudioMotion), "ExistingVisibilityNode", null),
                transpiler: new HarmonyMethod(typeof(StudioMotion), "GuardVisibilityIcon", null));
        }
        catch (Exception error)
        {
            Logger.LogWarning("The visibility icon could not be protected: " + error.Message);
        }

        try
        {
            PatchFrameMode(type);
        }
        catch (Exception error)
        {
            // Only EXPORT FRAME is lost: it tells the user when pressed.
            Logger.LogWarning("EXPORT FRAME is not available: " + error.Message);
        }

        try
        {
            PatchSceneNames();
        }
        catch (Exception error)
        {
            // Only the scene name is lost: exports then go to "Unsaved scene …".
            Logger.LogWarning("The name of the scene could not be followed: " + error.Message);
        }
    }

    private void UnpatchKKBridge()
    {
        if (harmony != null) harmony.UnpatchSelf();
        if (plugin == this) plugin = null;
    }

    private static void AfterCreatePanel(Component __instance)
    {
        if (plugin == null) return;
        try
        {
            plugin.AddPhysicsButton(__instance);
        }
        catch (Exception error)
        {
            plugin.Logger.LogError(error);
        }
    }

    private static bool BeforeStartVmd(Component __instance, ref IEnumerator __result)
    {
        if (plugin == null) return true;
        if (plugin.writer == null && (!plugin.exportingScene || plugin.allStartingVmd) && (!plugin.exportingCard || plugin.allStartingVmd) && (!plugin.exportingAll || plugin.allStartingVmd)
            && (!frameMode || !plugin.IsVmdExporting()))
        {
            // KKBridge's own button while EXPORT FRAME is not running: a normal export.
            if (!frameMode) plugin.exportSubfolder = null;
            plugin.VmdExportStarting(__instance);
            return true;
        }
        plugin.SetStatus(plugin.exportingAll ? "Wait until EXPORT ALL finishes."
            : plugin.exportingScene ? "Wait until EXPORT SCENE finishes." : "A physics capture is already running.");
        __result = new object[0].GetEnumerator();
        return false;
    }

    private void AddPhysicsButton(Component instance)
    {
        Text vmdText = GetMember(instance, "_exportButtonText") as Text;
        if (vmdText == null) throw new MissingMemberException("KKBridge's VMD button was not found.");
        Button vmdButton = vmdText.GetComponentInParent<Button>();
        RectTransform vmdRect = (RectTransform)vmdButton.transform;
        Vector2 position = vmdRect.anchoredPosition - new Vector2(0f, vmdRect.sizeDelta.y + 6f);
        GameObject button = (GameObject)createPanelButton.Invoke(instance, new object[]
        {
            "ExportPhysicsButton", vmdRect.parent, PhysicsButtonLabel, position,
            vmdButton.GetComponent<Image>().color, vmdText.color, UserButton(StartPhysicsExport)
        });
        physicsButtonText = button.GetComponentInChildren<Text>();
        bridge = instance;
        UpdatePhysicsButton();
        RectTransform scene = AddSceneButton(instance, (RectTransform)button.transform, vmdButton.GetComponent<Image>().color, vmdText.color);
        RectTransform frame = AddFrameButton(instance, scene, vmdButton.GetComponent<Image>().color, vmdText.color);
        RectTransform all = AddAllButton(instance, frame, vmdButton.GetComponent<Image>().color, vmdText.color);
        FitPanel(all);
    }

    private bool IsVmdExporting()
    {
        return bridge != null && (bool)vmdExporting.GetValue(bridge);
    }

    private void StartPhysicsExport()
    {
        if (writer != null || exportingScene || exportingCard || IsVmdExporting())
        {
            SetStatus("An export is already running.");
            return;
        }
        StartCoroutine(Capture(true));
    }

    private float GetTimelineDuration()
    {
        Type compatibility = bridge.GetType().Assembly.GetType("KKBridge.Compatibility.TimelineCompatibility", true);
        if (!(bool)compatibility.GetMethod("Init", StaticMembers).Invoke(null, null))
            throw new InvalidOperationException("KKBridge could not connect to Timeline.");

        var getDuration = (Func<float>)BindTimelineMethod(compatibility, "GetDuration", typeof(Func<float>));
        float duration = getDuration();
        if (float.IsNaN(duration) || float.IsInfinity(duration) || duration <= 0f)
            throw new InvalidOperationException("Timeline does not have a valid duration.");

        getPlaybackTime = (Func<float>)BindTimelineMethod(compatibility, "GetPlaybackTime", typeof(Func<float>));
        getIsPlaying = (Func<bool>)BindTimelineMethod(compatibility, "GetIsPlaying", typeof(Func<bool>));
        playTimeline = (Action)BindTimelineMethod(compatibility, "Play", typeof(Action));
        Type timeline = Type.GetType("Timeline.Timeline, Timeline", true);
        pauseTimeline = (Action)BindTimelineMethod(timeline, "Pause", typeof(Action));
        stopTimeline = (Action)BindTimelineMethod(timeline, "Stop", typeof(Action));
        return duration;
    }

    private static Delegate BindTimelineMethod(Type type, string methodName, Type delegateType)
    {
        MethodInfo method = type.GetMethod(methodName, StaticMembers, null, Type.EmptyTypes, null);
        if (method == null) throw new MissingMethodException(type.FullName, methodName);
        return Delegate.CreateDelegate(delegateType, method);
    }

    private void UpdatePhysicsButton()
    {
        if (physicsButtonText != null)
            physicsButtonText.text = capturingTimeline ? "EXPORTING PHYSICS..." : PhysicsButtonLabel;
    }

    private void EndTimelineCapture()
    {
        if (!capturingTimeline) return;
        capturingTimeline = false;
        Time.timeScale = previousTimeScale;
        UpdatePhysicsButton();
        try
        {
            if (getIsPlaying()) pauseTimeline();
        }
        catch (Exception error)
        {
            Logger.LogError(error);
        }
    }
}
