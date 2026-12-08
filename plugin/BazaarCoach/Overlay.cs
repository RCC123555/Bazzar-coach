using System;
using UnityEngine;

namespace BazaarCoach
{
    /// <summary>
    /// In-game HUD anchored on the tree strip to the right of the board (user's red box).
    /// Transparent by default (30%), expanded by default, F6 opens the settings panel,
    /// F7 cycles expanded / collapsed / hidden. It only consumes mouse input while the
    /// settings panel is open or drag mode is enabled.
    /// </summary>
    internal sealed class Overlay
    {
        public enum Mode { Expanded, Collapsed, Hidden }

        public CoachSettings Settings = new CoachSettings();
        public bool SettingsOpen;
        public string Toast;
        private float _toastUntil;

        private Mode _mode = Mode.Expanded;
        private Font _font;
        private int _fontSize = -1;
        private Texture2D _bg, _accent, _fill, _row;
        private GUIStyle _line, _small, _tiny, _title, _verdict;
        private bool _dragging;
        private Vector2 _dragOffset;
        private Rect _panelRect;

        public Mode Current => _mode;
        public void SetMode(string m)
        {
            if (m == "collapsed") _mode = Mode.Collapsed;
            else if (m == "hidden") _mode = Mode.Hidden;
            else _mode = Mode.Expanded;
        }
        public void Cycle()
        {
            _mode = _mode == Mode.Expanded ? Mode.Collapsed : (_mode == Mode.Collapsed ? Mode.Hidden : Mode.Expanded);
        }
        public string ModeName => _mode.ToString().ToLowerInvariant();

        public void ShowToast(string msg, float secs = 3f) { Toast = msg; _toastUntil = Time.unscaledTime + secs; }

        private static Texture2D Tex(Color c)
        {
            var t = new Texture2D(1, 1);
            t.SetPixel(0, 0, c);
            t.Apply();
            return t;
        }

        private Font F()
        {
            if (_font != null && _fontSize == Settings.FontSize) return _font;
            try
            {
                _fontSize = Settings.FontSize;
                _font = Font.CreateDynamicFontFromOSFont(
                    new[] { "Microsoft YaHei", "Microsoft YaHei UI", "SimHei", "Arial Unicode MS", "Arial" }, _fontSize);
            }
            catch { }
            return _font;
        }

        private void Styles()
        {
            if (_line != null) return;
            _bg = Tex(new Color(0.043f, 0.055f, 0.071f, 1f));
            _accent = Tex(new Color(0.788f, 0.639f, 0.306f, 0.95f));
            _fill = Tex(new Color(0.788f, 0.639f, 0.306f, 0.55f));
            _row = Tex(new Color(1f, 1f, 1f, 0.05f));
            var f = F();
            _line = new GUIStyle(GUI.skin.label) { fontSize = Settings.FontSize, richText = false, wordWrap = false };
            _small = new GUIStyle(GUI.skin.label) { fontSize = Mathf.Max(10, Settings.FontSize - 2), richText = false, wordWrap = false };
            _tiny = new GUIStyle(GUI.skin.label) { fontSize = Mathf.Max(9, Settings.FontSize - 3), richText = false, wordWrap = false };
            _title = new GUIStyle(GUI.skin.label) { fontSize = Settings.FontSize, fontStyle = FontStyle.Bold, wordWrap = false };
            _verdict = new GUIStyle(GUI.skin.label) { fontSize = Mathf.Max(10, Settings.FontSize - 1), richText = false, wordWrap = true };
            if (f != null) { _line.font = f; _small.font = f; _tiny.font = f; _title.font = f; _verdict.font = f; }
            _line.normal.textColor = new Color(0.92f, 0.94f, 0.96f);
            _title.normal.textColor = new Color(0.98f, 0.85f, 0.55f);
            _small.normal.textColor = new Color(0.72f, 0.78f, 0.85f);
            _tiny.normal.textColor = new Color(0.55f, 0.60f, 0.67f);
            _verdict.normal.textColor = new Color(0.66f, 0.92f, 0.72f);
        }

        private static string Trunc(string s, int n)
        {
            if (string.IsNullOrEmpty(s)) return "";
            return s.Length <= n ? s : s.Substring(0, n - 1) + "…";
        }

        private static Color KindColor(string kind, bool top)
        {
            switch (kind)
            {
                case "buy": return top ? new Color(1f, 0.86f, 0.52f) : new Color(0.92f, 0.94f, 0.96f);
                case "reroll": return new Color(0.55f, 0.85f, 1f);
                case "skip": return new Color(0.62f, 0.66f, 0.72f);
                case "event": return new Color(0.62f, 0.95f, 0.70f);
                case "levelup": return new Color(0.80f, 0.75f, 1f);
                default: return new Color(0.9f, 0.9f, 0.9f);
            }
        }

        public void Draw(StateReader reader, Bridge bridge)
        {
            try
            {
                Styles();
                if (SettingsOpen) DrawSettings();
                if (_mode != Mode.Hidden || SettingsOpen) DrawPanel(reader, bridge);
                if (!string.IsNullOrEmpty(Toast) && Time.unscaledTime < _toastUntil)
                {
                    var r = new Rect(Screen.width * 0.5f - 150f, 24f, 300f, 24f);
                    GUI.DrawTexture(r, _bg);
                    var s = new GUIStyle(_small) { alignment = TextAnchor.MiddleCenter };
                    GUI.Label(r, Toast, s);
                }
            }
            catch (Exception e) { Debug.LogWarning("[BazaarCoach.Hud] draw: " + e.Message); }
        }

        private Rect PanelRect(float h)
        {
            float w = Settings.Width;
            float x = Mathf.Clamp(Screen.width * Settings.AnchorX, 4f, Mathf.Max(4f, Screen.width - w - 4f));
            float y = Mathf.Clamp(Screen.height * Settings.AnchorY, 4f, Mathf.Max(4f, Screen.height - h - 4f));
            return new Rect(x, y, w, h);
        }

        private void DrawPanel(StateReader reader, Bridge bridge)
        {
            if (_mode == Mode.Collapsed)
            {
                var adv0 = bridge.Latest;
                float w0 = Settings.Width;
                var r0 = PanelRect(26f);
                r0.y = Mathf.Clamp(Screen.height * Settings.AnchorY, 4f, Screen.height - 30f);
                _panelRect = r0;
                Blit(r0, _bg, Settings.Opacity);
                GUI.DrawTexture(new Rect(r0.x, r0.y, 3f, r0.height), _accent);
                string main = adv0?.Top != null
                    ? "▲ " + Trunc(adv0.Top.Label, 18) + "  " + adv0.Top.Pct + "%"
                    : (reader.ClientType == null ? "引擎未连接 · F9 探针" : "等待局面…");
                GUI.Label(new Rect(r0.x + 9f, r0.y + 3f, w0 - 130f, 20f), main, _line);
                var right = new GUIStyle(_tiny) { alignment = TextAnchor.MiddleRight };
                string tail = adv0 != null ? adv0.PhaseLabel + "  声望" + adv0.Prestige + "  " + adv0.Gold + "金" : "";
                GUI.Label(new Rect(r0.x + w0 - 122f, r0.y + 5f, 115f, 18f), tail, right);
                return;
            }

            var adv = bridge.Latest;
            var opts = adv?.Options ?? new Offer[0];
            int rows = Mathf.Clamp(opts.Length, 1, 6);
            float rowH = Settings.FontSize + 14f;
            float headH = 26f, footH = 20f, verdictH = 30f;
            float h = headH + rows * rowH + verdictH + footH;
            var rect = PanelRect(h);
            _panelRect = rect;
            HandleDrag(rect);

            Blit(rect, _bg, Settings.Opacity);
            GUI.DrawTexture(new Rect(rect.x, rect.y, 3f, rect.height), _accent);

            float cy = rect.y + 4f;
            string hdr = adv != null
                ? adv.PhaseLabel + "   声望 " + adv.Prestige + "   " + adv.Gold + "金   " + CtxName(adv.Context)
                : "引擎未连接 · F9 探针";
            GUI.Label(new Rect(rect.x + 9f, cy, rect.width - 18f, 20f), hdr, _title);
            cy += headH;

            if (opts.Length == 0)
            {
                GUI.Label(new Rect(rect.x + 9f, cy, rect.width - 18f, 18f),
                          reader.ClientType == null ? "等待游戏状态…" : "等待建议…", _small);
            }
            foreach (var o in opts)
            {
                if (o == null) continue;
                bool top = o == opts[0];
                var rowRect = new Rect(rect.x + 6f, cy, rect.width - 12f, rowH - 2f);
                GUI.DrawTexture(rowRect, _row);
                // share bar
                float fillW = Mathf.Clamp01((o.Share > 0f ? o.Share : o.Pct / 100f)) * (rowRect.width - 4f);
                GUI.DrawTexture(new Rect(rowRect.x + 2f, rowRect.y + rowRect.height - 3f, fillW, 2f), _fill);

                var st = new GUIStyle(_line) { normal = { textColor = KindColor(o.Kind, top) } };
                string left = (top ? "★ " : "· ") + Trunc(o.Label, 20) + "  " + o.Pct + "%";
                GUI.Label(new Rect(rowRect.x + 4f, rowRect.y, rowRect.width - 10f, rowRect.height), left, st);
                string en = (Settings.ShowEn && !string.IsNullOrEmpty(o.LabelEn)) ? Trunc(o.LabelEn, 26) : null;
                if (en != null)
                    GUI.Label(new Rect(rowRect.x + 4f, rowRect.y + rowRect.height - 12f, rowRect.width - 10f, 12f), en, _tiny);
                cy += rowH;
            }

            if (adv != null && !string.IsNullOrEmpty(adv.Verdict))
                GUI.Label(new Rect(rect.x + 9f, cy - 2f, rect.width - 18f, verdictH), Trunc(adv.Verdict, 110), _verdict);
            else if (adv != null && adv.Budget?["note"] != null)
                GUI.Label(new Rect(rect.x + 9f, cy - 2f, rect.width - 18f, verdictH), adv.Budget["note"].ToString(), _verdict);

            cy = rect.y + rect.height - footH + 1f;
            string foot = "F6 设置 · F7 模式 · F9 探针";
            GUI.Label(new Rect(rect.x + 9f, cy, rect.width - 18f, 16f), foot, _tiny);
            if (adv != null && adv.Budget?["reserve"] != null)
            {
                var rightS = new GUIStyle(_tiny) { alignment = TextAnchor.MiddleRight };
                GUI.Label(new Rect(rect.x + rect.width - 170f, cy, 160f, 16f),
                          "保底 " + adv.Budget["reserve"].ToString() + "金", rightS);
            }
        }

        private static string CtxName(string ctx)
        {
            switch (ctx)
            {
                case "shop": return "商店";
                case "event": return "事件";
                case "levelup": return "升级";
                case "combat": return "战斗";
                default: return "";
            }
        }

        private static void Blit(Rect r, Texture2D t, float alpha)
        {
            var c = GUI.color;
            GUI.color = new Color(c.r, c.g, c.b, alpha);
            GUI.DrawTexture(r, t);
            GUI.color = c;
        }

        private void HandleDrag(Rect rect)
        {
            if (!Settings.DragMode) return;
            var e = Event.current;
            if (e == null) return;
            if (e.type == EventType.MouseDown && rect.Contains(e.mousePosition))
            {
                _dragging = true;
                _dragOffset = e.mousePosition - new Vector2(rect.x, rect.y);
                e.Use();
            }
            else if (_dragging && e.type == EventType.MouseDrag)
            {
                var p = e.mousePosition - _dragOffset;
                Settings.AnchorX = Mathf.Clamp01(p.x / Mathf.Max(1f, Screen.width));
                Settings.AnchorY = Mathf.Clamp01(p.y / Mathf.Max(1f, Screen.height));
                e.Use();
            }
            else if (_dragging && (e.type == EventType.MouseUp || e.rawType == EventType.MouseUp))
            {
                _dragging = false;
                Settings.Save();
                e.Use();
            }
        }

        private void DrawSettings()
        {            float w = 360f;
            float h = 250f;
            float x = Mathf.Clamp(Screen.width - w - 16f, 4f, Screen.width - w - 4f);
            float y = Mathf.Clamp(Screen.height * 0.28f, 4f, Screen.height - h - 4f);
            var rect = new Rect(x, y, w, h);
            Blit(rect, _bg, 0.92f);
            GUI.DrawTexture(new Rect(rect.x, rect.y, w, 2f), _accent);
            GUI.Label(new Rect(x + 10f, y + 6f, w - 20f, 20f), "大巴扎教练 · 设置（F6 关闭）", _title);

            float cy = y + 34f;
            GUI.Label(new Rect(x + 10f, cy, 90f, 18f), "不透明度", _small);
            float op = GUI.HorizontalSlider(new Rect(x + 100f, cy + 3f, 180f, 16f), Settings.Opacity, 0.10f, 0.95f);
            GUI.Label(new Rect(x + 288f, cy, 60f, 18f), Mathf.RoundToInt(op * 100f) + "%", _small);
            if (Mathf.Abs(op - Settings.Opacity) > 0.001f) { Settings.Opacity = op; Settings.Save(); }
            cy += 26f;

            GUI.Label(new Rect(x + 10f, cy, 90f, 18f), "字号", _small);
            float fs = GUI.HorizontalSlider(new Rect(x + 100f, cy + 3f, 180f, 16f), Settings.FontSize, 10f, 18f);
            GUI.Label(new Rect(x + 288f, cy, 60f, 18f), Mathf.RoundToInt(fs).ToString(), _small);
            if (Mathf.Abs(fs - Settings.FontSize) > 0.001f) { Settings.FontSize = Mathf.RoundToInt(fs); _line = null; Settings.Save(); }
            cy += 30f;

            GUI.Label(new Rect(x + 10f, cy, 90f, 18f), "位置", _small);
            if (GUI.Button(new Rect(x + 100f, cy - 2f, 55f, 22f), "右侧")) { Settings.Preset("right"); Settings.Save(); }
            if (GUI.Button(new Rect(x + 158f, cy - 2f, 55f, 22f), "底部")) { Settings.Preset("bottom"); Settings.Save(); }
            if (GUI.Button(new Rect(x + 216f, cy - 2f, 55f, 22f), "顶部")) { Settings.Preset("top"); Settings.Save(); }
            if (GUI.Button(new Rect(x + 274f, cy - 2f, 55f, 22f), "居中")) { Settings.Preset("center"); Settings.Save(); }
            cy += 32f;

            Settings.ShowEn = GUI.Toggle(new Rect(x + 100f, cy, 120f, 20f), Settings.ShowEn, "显示英文对照");
            Settings.DragMode = GUI.Toggle(new Rect(x + 230f, cy, 110f, 20f), Settings.DragMode, "拖动模式");
            if (GUI.changed) Settings.Save();
            cy += 28f;

            GUI.Label(new Rect(x + 10f, cy, w - 20f, 18f),
                      "拖动模式：按住面板拖动；关闭后正常点游戏。", _tiny);
            cy += 22f;
            if (GUI.Button(new Rect(x + 10f, cy, 100f, 24f), "恢复默认"))
            {
                var d = new CoachSettings();
                Settings.AnchorX = d.AnchorX; Settings.AnchorY = d.AnchorY;
                Settings.Width = d.Width; Settings.Opacity = 0.30f; Settings.FontSize = 13;
                Settings.ShowEn = true; Settings.DragMode = false;
                _line = null; Settings.Save();
            }
            if (GUI.Button(new Rect(x + w - 110f, cy, 100f, 24f), "关闭")) { SettingsOpen = false; Settings.Save(); }
        }
    }
}
