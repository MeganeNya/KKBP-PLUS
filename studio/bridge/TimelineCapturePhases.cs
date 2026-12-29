using System;
using System.Reflection;
using HarmonyLib;

namespace KKBridgeFix
{
    // Keep Timeline's normal Update / post-LateUpdate evaluation order while
    // the exporter controls the clock explicitly. Seeking both phases before
    // a rendered frame is insufficient: Animator can overwrite that pose.
    internal static class TimelineCapturePhases
    {
        private const string PatchId = "KKBridge.Export.FixedTimelinePhases.v1";
        private static Harmony patches;
        private static MethodInfo interpolate;
        private static bool active;

        public static void Begin()
        {
            if (patches == null)
            {
                Type timeline = Type.GetType("Timeline.Timeline,Timeline", true);
                const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
                MethodInfo before = timeline.GetMethod("InterpolateBefore", flags);
                MethodInfo after = timeline.GetMethod("InterpolateAfter", flags);
                interpolate = timeline.GetMethod("Interpolate", flags, null, new Type[] { typeof(bool) }, null);
                if (before == null || after == null || interpolate == null)
                    throw new InvalidOperationException("Unsupported Timeline version: capture phases were not found.");
                Harmony candidate = new Harmony(PatchId);
                try
                {
                    candidate.Patch(before, new HarmonyMethod(typeof(TimelineCapturePhases).GetMethod("Before", BindingFlags.Static | BindingFlags.NonPublic)));
                    candidate.Patch(after, new HarmonyMethod(typeof(TimelineCapturePhases).GetMethod("After", BindingFlags.Static | BindingFlags.NonPublic)));
                    patches = candidate;
                }
                catch
                {
                    candidate.UnpatchSelf();
                    throw;
                }
            }
            active = true;
        }

        public static void End() { active = false; }

        private static bool Before(object __instance)
        {
            if (!active) return true;
            interpolate.Invoke(__instance, new object[] { true });
            return false; // Do not advance playbackTime from wall-clock time.
        }

        private static bool After(object __instance)
        {
            if (!active) return true;
            interpolate.Invoke(__instance, new object[] { false });
            return false;
        }
    }
}
