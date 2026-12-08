using System;
using System.IO;
using BepInEx;
using Newtonsoft.Json;

namespace BazaarCoach
{
    /// <summary>User-adjustable HUD settings, persisted next to the probe files.</summary>
    internal sealed class CoachSettings
    {
        public int Version = 1;

        /// <summary>Anchor as a fraction of the screen (top-left of the panel).</summary>
        public float AnchorX = 0.862f;
        public float AnchorY = 0.400f;

        public float Width = 360f;
        public float Opacity = 0.30f;
        public int FontSize = 13;

        /// <summary>expanded | collapsed | hidden</summary>
        public string Mode = "expanded";
        public bool ShowEn = true;
        public bool DragMode = false;

        public static string Dir => Path.Combine(Paths.GameRootPath, "BazaarCoach");
        public static string FilePath => Path.Combine(Dir, "settings.json");

        public static CoachSettings Load()
        {
            try
            {
                if (File.Exists(FilePath))
                {
                    var s = JsonConvert.DeserializeObject<CoachSettings>(File.ReadAllText(FilePath));
                    if (s != null) { s.Sanitize(); return s; }
                }
            }
            catch (Exception) { }
            return new CoachSettings();
        }

        public void Sanitize()
        {
            if (Width < 260f) Width = 260f;
            if (Width > 640f) Width = 640f;
            if (Opacity < 0.10f) Opacity = 0.10f;
            if (Opacity > 0.95f) Opacity = 0.95f;
            if (FontSize < 10) FontSize = 10;
            if (FontSize > 18) FontSize = 18;
            if (AnchorX < 0f) AnchorX = 0f;
            if (AnchorX > 0.95f) AnchorX = 0.95f;
            if (AnchorY < 0f) AnchorY = 0f;
            if (AnchorY > 0.95f) AnchorY = 0.95f;
            if (Mode != "expanded" && Mode != "collapsed" && Mode != "hidden") Mode = "expanded";
        }

        public void Save()
        {
            try
            {
                Directory.CreateDirectory(Dir);
                File.WriteAllText(FilePath, JsonConvert.SerializeObject(this, Formatting.Indented));
            }
            catch (Exception) { }
        }

        public void Preset(string name)
        {
            // The board of The Bazaar occupies the middle; the tree strip on the right
            // stays readable and does not cover the shelf, hand or hero.
            switch (name)
            {
                case "right": AnchorX = 0.862f; AnchorY = 0.400f; Width = 360f; break;
                case "bottom": AnchorX = 0.700f; AnchorY = 0.780f; Width = 420f; break;
                case "top": AnchorX = 0.862f; AnchorY = 0.100f; Width = 360f; break;
                case "center": AnchorX = 0.500f; AnchorY = 0.200f; Width = 420f; break;
            }
        }
    }
}
