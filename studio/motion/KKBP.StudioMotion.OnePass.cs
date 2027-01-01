using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using Studio;
using UnityEngine;

// EXPORT ALL in one pass. It used to play the whole Timeline once for the scenery, once for KKBridge's take and
// once more for the physics of every character: the same frames, drawn again each time. Now the three of them read
// the same game frames.
//
// KKBridge leads: its own coroutine is advanced here by hand, one step per sampled frame, so its bodies, faces and
// camera come out as with "Export Timeline to VMD". It moves Timeline to an exact time (frame / 30), at a time scale
// of 1. The physics used to follow Studio's clock instead, and drifted from the take when the scene had another
// time scale.
public sealed partial class StudioMotion
{
    // One .kkmotion being written: every bone of a character, frame by frame.
    private sealed class MotionFile
    {
        public readonly string path;
        public int frames;
        private readonly List<Transform> bones = new List<Transform>();
        private readonly Matrix4x4 origin;
        private readonly BinaryWriter writer;
        private readonly float[] values;
        private readonly byte[] buffer;

        public MotionFile(Component character, string path, int rate)
        {
            this.path = path;
            var seen = new HashSet<Transform>();
            var bindPositions = new Dictionary<Transform, Vector3>();
            origin = character.transform.worldToLocalMatrix;
            foreach (SkinnedMeshRenderer renderer in character.GetComponentsInChildren<SkinnedMeshRenderer>(false))
            {
                if (!renderer.enabled || renderer.sharedMesh == null) continue;
                Transform[] rendererBones = renderer.bones;
                Matrix4x4[] bindposes = renderer.sharedMesh.bindposes;
                Matrix4x4 rendererToCharacter = origin * renderer.localToWorldMatrix;
                for (int i = 0; i < rendererBones.Length; i++)
                {
                    Transform bone = rendererBones[i];
                    if (bone == null) continue;
                    if (seen.Add(bone)) bones.Add(bone);
                    if (bindposes != null && i < bindposes.Length && !bindPositions.ContainsKey(bone))
                        bindPositions.Add(bone, (rendererToCharacter * bindposes[i].inverse).MultiplyPoint3x4(Vector3.zero));
                }
            }
            if (bones.Count == 0) throw new InvalidOperationException("The character has no visible bones.");
            // KKBP turns rigid accessories and Studio joints into deform bones in Blender,
            // so record the whole active hierarchy, not only the skinning bones.
            foreach (Transform node in character.GetComponentsInChildren<Transform>(false))
                if (node != character.transform && seen.Add(node)) bones.Add(node);
            var indices = new Dictionary<Transform, int>();
            for (int i = 0; i < bones.Count; i++) indices[bones[i]] = i;
            values = new float[bones.Count * 16];
            buffer = new byte[values.Length * 4];

            if (File.Exists(path + ".tmp")) File.Delete(path + ".tmp");
            writer = new BinaryWriter(File.Open(path + ".tmp", FileMode.CreateNew, FileAccess.Write));
            try
            {
                writer.Write(Encoding.ASCII.GetBytes("KKBPMOT4"));
                writer.Write(rate);
                writer.Write(bones.Count);
                writer.Write(0);
                foreach (Transform bone in bones)
                {
                    byte[] name = Encoding.UTF8.GetBytes(bone.name);
                    writer.Write(name.Length);
                    writer.Write(name);
                    int parentIndex;
                    if (bone.parent == null || !indices.TryGetValue(bone.parent, out parentIndex)) parentIndex = -1;
                    writer.Write(parentIndex);
                    Write(bone.localPosition);
                    writer.Write(bone.GetInstanceID());
                    Vector3 bindPosition;
                    if (!bindPositions.TryGetValue(bone, out bindPosition))
                        bindPosition = new Vector3(float.NaN, float.NaN, float.NaN);
                    Write(bindPosition);
                }
            }
            catch
            {
                Discard();
                throw;
            }
        }

        private void Write(Vector3 v)
        {
            writer.Write(v.x);
            writer.Write(v.y);
            writer.Write(v.z);
        }

        public void WriteFrame()
        {
            int at = 0;
            foreach (Transform bone in bones)
            {
                if (bone == null) throw new InvalidOperationException("The character changed during the capture.");
                Matrix4x4 m = origin * bone.localToWorldMatrix;
                values[at++] = m.m00; values[at++] = m.m01; values[at++] = m.m02; values[at++] = m.m03;
                values[at++] = m.m10; values[at++] = m.m11; values[at++] = m.m12; values[at++] = m.m13;
                values[at++] = m.m20; values[at++] = m.m21; values[at++] = m.m22; values[at++] = m.m23;
                values[at++] = m.m30; values[at++] = m.m31; values[at++] = m.m32; values[at++] = m.m33;
            }
            Buffer.BlockCopy(values, 0, buffer, 0, buffer.Length);
            writer.Write(buffer);
            frames++;
        }

        public void Finish()
        {
            writer.BaseStream.Seek(16, SeekOrigin.Begin);
            writer.Write(frames);
            writer.Close();
            if (frames == 0)
            {
                File.Delete(path + ".tmp");
                return;
            }
            if (File.Exists(path)) File.Delete(path);   // EXPORT ALL writes to a fixed name
            File.Move(path + ".tmp", path);
        }

        public void Discard()
        {
            writer.Close();
            File.Delete(path + ".tmp");
        }
    }

    // What the single pass was asked for and how it went.
    private sealed class OnePass
    {
        public List<AllCharacter> characters;
        public string folder;
        public bool physics;
        public bool started;     // some of it ran: with an error, the scenery it was sampling is not complete
        public string error;
        public Action<string> report;
        public readonly Dictionary<OCIChar, int> ids = new Dictionary<OCIChar, int>();
    }

    private OnePass onePass;   // EXPORT ALL's, while EXPORT SCENE runs inside it

    // Hidden in the workspace of the scene: it has no meshes on, and its physics cannot be recorded.
    private static bool Hidden(AllCharacter character) { return !character.info.charInfo.visibleAll; }

    private static string PhysicsFile(int index, AllCharacter character)
    {
        return "fisicas/" + (index + 1) + "_" + SafeFolderName(character.name) + ".kkmotion";
    }

    // substeps: game frames per sampled frame (the scenery asks for more than one when its items have physics).
    // scenery: samples the scenery of frame n, for the first sceneryFrames frames; null when Timeline is empty.
    private IEnumerator RunOnePass(OnePass pass, int substeps, int sceneryFrames, Action<int> scenery)
    {
        pass.started = true;
        var end = new WaitForEndOfFrame();
        var files = new List<MotionFile>();
        IEnumerator take = null;
        Action<float> seek = null;
        float duration = 0f;
        int rate = 30 * substeps;
        int oldRate = Time.captureFramerate, oldSync = QualitySettings.vSyncCount;
        bool more = false;
        try
        {
            try
            {
                duration = GetTimelineDuration();
                seek = (Action<float>)Delegate.CreateDelegate(typeof(Action<float>),
                    Type.GetType("Timeline.Timeline, Timeline", true).GetMethod("Seek", StaticMembers, null, new[] { typeof(float) }, null));
                stopTimeline();
                if (pass.physics)
                {
                    Directory.CreateDirectory(Path.Combine(pass.folder, "fisicas"));
                    for (int i = 0; i < pass.characters.Count; i++)
                        files.Add(Hidden(pass.characters[i]) ? null : new MotionFile(pass.characters[i].info.charInfo,
                            Path.Combine(pass.folder, PhysicsFile(i, pass.characters[i])), 30));
                }
                take = TimelineTake();
                more = take.MoveNext();   // Timeline stands at 0, waiting for the end of this game frame
                if (!more) pass.error = "KKBridge did not start the take";
            }
            catch (Exception error)
            {
                pass.error = error.Message;
                Logger.LogError(error);
            }
            if (pass.error != null) yield break;

            // The physics settle on the first pose, as when the user waits before pressing play: two seconds at 0.
            QualitySettings.vSyncCount = 0;   // the monitor does not set the pace
            int restRate = Math.Min(rate, 60);
            Time.captureFramerate = restRate;
            for (int i = pass.physics || substeps > 1 ? 2 * restRate : 2; i > 0; i--) yield return null;
            Time.captureFramerate = rate;
            yield return end;

            int total = Math.Max(1, Mathf.CeilToInt(duration * 30f));
            float last = -1f;
            for (int frame = 0; ; frame++)
            {
                float time = 0f, next = 0f;
                try
                {
                    // KKBridge moves Timeline to the next frame as soon as it has read this one: it goes last
                    time = getPlaybackTime();
                    if (scenery != null && frame < sceneryFrames) scenery(frame);
                    if (frame == 0 || (time > last && time < duration))
                        foreach (MotionFile file in files) if (file != null) file.WriteFrame();
                    more = take.MoveNext();
                    if (more)
                    {
                        if (pass.ids.Count < pass.characters.Count) ReadTakeIds(pass.ids);
                        next = getPlaybackTime();
                    }
                    else
                        while (scenery != null && ++frame < sceneryFrames) scenery(frame);   // rounding, or the user cancelled
                }
                catch (Exception error)
                {
                    pass.error = error.Message;
                    Logger.LogError(error);
                }
                if (pass.error != null || !more) break;
                if (frame % 30 == 0)
                    pass.report("animation, frame " + Math.Min(frame + 1, total) + " of " + total
                        + (substeps > 1 ? " (physics at " + rate + " FPS)" : "") + ". Do not touch the scene.");
                last = time;
                for (int step = 1; step < substeps && next > time; step++)
                {
                    seek(time + (next - time) * step / substeps);
                    yield return end;
                    if (step == substeps - 1) seek(next);
                }
                yield return end;
            }
        }
        finally
        {
            if (take != null && more) ((IDisposable)take).Dispose();   // stopped halfway: it puts Timeline back
            Time.captureFramerate = oldRate;
            QualitySettings.vSyncCount = oldSync;
            for (int i = 0; i < files.Count; i++)
            {
                if (files[i] == null) continue;
                try
                {
                    if (pass.error != null || more) { files[i].Discard(); continue; }
                    files[i].Finish();
                    if (files[i].frames > 0) pass.characters[i].physics = PhysicsFile(i, pass.characters[i]);
                }
                catch (Exception error)
                {
                    pass.error = pass.error ?? error.Message;
                    Logger.LogError(error);
                }
            }
        }
    }

    // KKBridge's "Export Timeline to VMD", ready to be advanced.
    private IEnumerator TimelineTake()
    {
        MethodInfo start = bridge.GetType().GetMethod("ExportTimelineAnimation_Coroutine", InstanceMembers);
        exportSubfolder = null;
        allStartingVmd = true;
        try { return (IEnumerator)start.Invoke(bridge, null); }
        finally { allStartingVmd = false; }
    }
}
