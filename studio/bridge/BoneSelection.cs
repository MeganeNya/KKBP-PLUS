using System;
using System.Collections.Generic;
using UnityEngine;

namespace KKBridgeFix
{
    // Select one skin hierarchy for both parent lookup and exported samples.
    public static class BoneSelection
    {
        public static Dictionary<string, Transform> Select(
            Transform root, Dictionary<string, Transform> previous)
        {
            if (root == null || previous == null) return previous;
            SkinnedMeshRenderer best = null;
            int bestScore = -1;
            foreach (SkinnedMeshRenderer renderer in root.GetComponentsInChildren<SkinnedMeshRenderer>(true))
            {
                Transform[] bones = renderer.bones;
                if (bones == null || bones.Length == 0) continue;
                string name = renderer.name.ToLowerInvariant();
                int score = bones.Length;
                // Face and clothes may have their own reference armatures.
                // The body skin defines the animated body hierarchy.
                if (name.Contains("body")) score += 1000000;
                if (name.Contains("face") || name.Contains("hair")) score -= 100000;
                if (score > bestScore) { best = renderer; bestScore = score; }
            }
            if (best == null) return previous;

            Dictionary<string, Transform> selected = new Dictionary<string, Transform>(previous);
            HashSet<Transform> visited = new HashSet<Transform>();
            foreach (Transform bone in best.bones)
            {
                Transform current = bone;
                while (current != null && current != root && visited.Add(current))
                {
                    if (previous.ContainsKey(current.name)) selected[current.name] = current;
                    current = current.parent;
                }
            }
            // Include mapped helper bones not directly used by a vertex group.
            Transform skinRoot = best.rootBone;
            if (skinRoot != null)
            {
                Queue<Transform> queue = new Queue<Transform>();
                queue.Enqueue(skinRoot);
                while (queue.Count > 0)
                {
                    Transform bone = queue.Dequeue();
                    if (!visited.Contains(bone) && previous.ContainsKey(bone.name))
                    {
                        selected[bone.name] = bone;
                        visited.Add(bone);
                    }
                    foreach (Transform child in bone) queue.Enqueue(child);
                }
            }
            return selected;
        }

        public static bool ShouldExport(Transform bone, Dictionary<string, Transform> selected)
        {
            Transform canonical;
            return bone != null && selected != null
                && selected.TryGetValue(bone.name, out canonical) && canonical == bone;
        }
    }
}
