using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;

// Unity 5.6 does not enumerate shader properties at runtime. Use the bundle inventory
// for the declared types, and HasProperty on the actual material for each variant.
public static partial class KKBPSceneExport
{
    private static class Properties
    {
        private static readonly Dictionary<string, string[][]> table = Load();

        private static Dictionary<string, string[][]> Load()
        {
            var result = new Dictionary<string, string[][]>(StringComparer.Ordinal);
            using (var stream = typeof(KKBPSceneExport).Assembly.GetManifestResourceStream("KKBP.Propiedades"))
            {
                if (stream == null) return result;
                using (var reader = new StreamReader(stream, Encoding.UTF8))
                {
                    string line;
                    while ((line = reader.ReadLine()) != null)
                    {
                        var fields = line.Split('\t');
                        if (fields.Length == 5)
                            result[fields[0]] = fields.Skip(1).Select(f =>
                                f == "-" ? new string[0] : f.Split(' ')).ToArray();
                    }
                }
            }
            return result;
        }

        public static string TextureRole(string name)
        {
            string[][] roles;
            if (table.TryGetValue("@textures", out roles))
            {
                if (Array.IndexOf(roles[0], name) >= 0) return "color";
                if (Array.IndexOf(roles[1], name) >= 0) return "normal";
            }
            return "data";
        }

        public static IEnumerable<string> Names(Material material, int kind)
        {
            string shader = material.shader.name;
            IEnumerable<string> legacy = kind == 0 ? ColorProps : kind == 1 ? FloatProps :
                                         kind == 2 ? VectorProps : TextureProps;
            if (kind == 1 && shader.StartsWith("xukmi/Effects/")) legacy = legacy.Concat(EffectFloatProps);
            string[][] props;
            if (table.TryGetValue("@properties", out props)) legacy = legacy.Concat(props[kind]);
            if (table.TryGetValue(shader, out props))
            {
                // A name such as _Tint can have different types in different shaders.
                // Keep legacy properties not mentioned by this copy of the shader.
                var known = new HashSet<string>(props.SelectMany(group => group));
                legacy = legacy.Where(name => !known.Contains(name)).Concat(props[kind]);
            }
            return legacy.Distinct().Where(name => material.HasProperty(name));
        }
    }
}
