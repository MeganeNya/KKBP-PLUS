using System;
using System.Collections.Generic;
using KKBridge.Vmd;
using Studio;
using UnityEngine;

namespace KKBridgeFix
{
    // Preserve native facial samples instead of folding unrelated gestures
    // into the same Japanese vowel. Names fit VMD's 15-byte morph field.
    public static class FaceCapture
    {
        public static string Code(string name)
        {
            uint hash = 2166136261;
            foreach (char ch in name) { hash ^= (byte)ch; hash = unchecked(hash * 16777619); }
            return "KKF" + hash.ToString("X8");
        }
        public static bool IsFace(string name)
        {
            return name.StartsWith("eye_") || name.StartsWith("kuti_") || name.StartsWith("mayuge.") || name.StartsWith("mayuge_");
        }
        public static void Append(List<VmdMorphFrame> frames, OCIChar character, uint frame)
        {
            if (frames == null || character == null || character.charInfo == null) return;
            List<SkinnedMeshRenderer> owners = new List<SkinnedMeshRenderer>();
            FaceBlendShape face = character.charInfo.fbsCtrl;
            if (face != null)
            {
                foreach (FBSBase control in new FBSBase[] {face.EyesCtrl, face.MouthCtrl, face.EyebrowCtrl})
                {
                    if (control == null || control.FBSTarget == null) continue;
                    foreach (FBSTargetInfo target in control.FBSTarget)
                    {
                        if (target == null) continue;
                        SkinnedMeshRenderer renderer = target.GetSkinnedMeshRenderer();
                        if (renderer != null && !owners.Contains(renderer)) owners.Add(renderer);
                    }
                }
            }
            AppendRoot(frames, character.charInfo.transform, frame, owners.ToArray());
        }
        public static void AppendRoot(List<VmdMorphFrame> frames, Transform root, uint frame)
        {
            AppendRoot(frames, root, frame, new SkinnedMeshRenderer[0]);
        }
        public static void AppendRoot(List<VmdMorphFrame> frames, Transform root, uint frame, SkinnedMeshRenderer[] owners)
        {
            if (root == null) return;
            Dictionary<string, float> weights = new Dictionary<string, float>();
            Dictionary<string, int> ranks = new Dictionary<string, int>();
            foreach (SkinnedMeshRenderer renderer in root.GetComponentsInChildren<SkinnedMeshRenderer>(true))
            {
                if (renderer == null || renderer.sharedMesh == null) continue;
                // Inactive reference duplicates must not shadow the live face.
                int rank = (renderer.gameObject.activeInHierarchy ? 100 : 0) + (renderer.enabled ? 10 : 0);
                // Several visible reference copies can have identical names.
                // The targets actually written by this character's face controller
                // are authoritative, regardless of hierarchy order or visibility.
                if (Array.IndexOf(owners, renderer) >= 0) rank += 10000;
                Mesh mesh = renderer.sharedMesh;
                for (int i=0; i<mesh.blendShapeCount; i++)
                {
                    string name = mesh.GetBlendShapeName(i);
                    if (!IsFace(name)) continue;
                    if (ranks.ContainsKey(name) && ranks[name] >= rank) continue;
                    float weight = renderer.GetBlendShapeWeight(i) / 100f;
                    if (float.IsNaN(weight) || float.IsInfinity(weight)) weight=0f;
                    weights[name] = weight;
                    ranks[name] = rank;
                }
            }
            if (weights.Count == 0) return;
            frames.Add(new VmdMorphFrame {MorphName="KKFACE1", FrameNumber=frame, Weight=1f});
            if (owners.Length > 0) frames.Add(new VmdMorphFrame {MorphName="KKFACEAUTH", FrameNumber=frame, Weight=1f});
            Dictionary<string,string> names = new Dictionary<string,string>();
            foreach (KeyValuePair<string,float> item in weights)
            {
                string code = Code(item.Key);
                if (names.ContainsKey(code) && names[code] != item.Key) throw new InvalidOperationException("Facial channel hash collision");
                names[code] = item.Key;
                // Emit zeros too: expression A must turn off when B takes over.
                frames.Add(new VmdMorphFrame {MorphName=code, FrameNumber=frame, Weight=item.Value});
            }
        }
    }
}
