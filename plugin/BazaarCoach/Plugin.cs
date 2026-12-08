using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using BepInEx;
using HarmonyLib;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace BazaarCoach
{
    [BepInPlugin("bazaarbazaar.coach", "BazaarCoach", "0.3.0")]
    public sealed class Plugin : BaseUnityPlugin
    {
        private StateReader _reader;
        private Bridge _bridge;
        private Overlay _overlay;
        private CoachSettings _settings;

        private float _nextPump;
        private float _nextAutoProbe;
        private bool _autoProbed;
        private bool _paused;
        private string _lastBridgeError;
        private object _kb;
        private Type _kbType;
        private Harmony _harmony;

        private const string RootDir = "BazaarCoach";

        private void Awake()
        {
            _settings = CoachSettings.Load();
            _reader = new StateReader();
            _bridge = new Bridge();
            _overlay = new Overlay { Settings = _settings };
            _overlay.SetMode(_settings.Mode);
            _autoProbed = false;
            _nextAutoProbe = Time.realtimeSinceStartup + 15f;

            try
            {
                _harmony = new Harmony("bazaarbazaar.coach.zh");
                Localizer.Install(_harmony, Logger);
            }
            catch (Exception e) { Logger.LogWarning("harmony: " + e.GetType().Name + ": " + e.Message); }

            Logger.LogInfo("BazaarCoach 0.3.0 loaded. F6 settings / F7 mode / F9 probe / F10 pause. Engine: http://127.0.0.1:8765");
            Logger.LogInfo("bpp: " + _reader.Diagnose());
            Logger.LogInfo("settings: anchor=" + _settings.AnchorX.ToString("0.00") + "," + _settings.AnchorY.ToString("0.00")
                           + " opacity=" + _settings.Opacity + " mode=" + _settings.Mode);
            StartCoroutine(SeedNames());
        }

        private void Update()
        {
            try
            {
                if (Time.realtimeSinceStartup >= _nextPump)
                {
                    _nextPump = Time.realtimeSinceStartup + 1.0f;
                    Pump();
                }
                PollHotkeys();
                WatchRequests();
                if (!_autoProbed && Time.realtimeSinceStartup >= _nextAutoProbe)
                {
                    _autoProbed = true;
                    if (SafeModeAutoProbe()) Logger.LogInfo("probe(auto) done");
                }
            }
            catch (Exception e) { Logger.LogWarning("update: " + e.GetType().Name + ": " + e.Message); }
        }

        private void Pump()
        {
            if (_paused) return;
            try
            {
                var state = _reader.Build();
                if (state == null) return;
                _bridge.PostState(state.ToString(Newtonsoft.Json.Formatting.None));
                var err = _bridge.Error;
                if (err != null && err != _lastBridgeError)
                {
                    _lastBridgeError = err;
                    Logger.LogWarning("engine: " + err);
                }
                else if (err == null && _lastBridgeError != null)
                {
                    _lastBridgeError = null;
                    Logger.LogInfo("engine: online");
                }
            }
            catch (Exception e) { Logger.LogWarning("pump: " + e.GetType().Name + ": " + e.Message); }
        }

        // ---------- Chinese names from the game's own localization service ----------
        private IEnumerator SeedNames()
        {
            float wait = 0f;
            while (true)
            {
                if (!Localizer.Ready) { yield return new WaitForSeconds(3f); continue; }
                var req = _bridge.Get("/catalog");
                while (!req.IsCompleted) yield return null;
                if (string.IsNullOrEmpty(req.Result)) { yield return new WaitForSeconds(10f); continue; }
                JArray cards = null;
                try { cards = JObject.Parse(req.Result)["cards"] as JArray; } catch { }
                if (cards == null) { yield return new WaitForSeconds(10f); continue; }

                var batch = new Dictionary<string, string>();
                int sent = 0, frame = 0;
                foreach (var c in cards)
                {
                    var key = c["key"]?.ToString();
                    if (string.IsNullOrEmpty(key)) continue;
                    if (Localizer.Translate(key, out var zh)) batch[key] = zh;
                    if (++frame % 25 == 0) yield return null;
                    if (batch.Count >= 300)
                    {
                        _bridge.PostNames(new Dictionary<string, string>(batch));
                        sent += batch.Count;
                        batch.Clear();
                        yield return null;
                    }
                }
                if (batch.Count > 0) { _bridge.PostNames(new Dictionary<string, string>(batch)); sent += batch.Count; }
                Logger.LogInfo("zh: translated " + sent + " keys (" + Localizer.Count + " cached)");
                wait = Localizer.Count > 0 ? 300f : 15f;   // retry often until the service exists
                yield return new WaitForSeconds(wait);
            }
        }

        // ---------- hotkeys (works with both legacy Input and Input System) ----------
        private void PollHotkeys()
        {
            if (Pressed("f6"))
            {
                _overlay.SettingsOpen = !_overlay.SettingsOpen;
                Logger.LogInfo("settings open=" + _overlay.SettingsOpen);
            }
            if (Pressed("f7")) ToggleHud();
            if (Pressed("f9")) DoProbe();
            if (Pressed("f10"))
            {
                _paused = !_paused;
                _overlay.ShowToast(_paused ? "教练已暂停" : "教练已恢复", 3f);
                Logger.LogInfo("paused=" + _paused);
            }
        }

        private bool Pressed(string key)
        {
            try
            {
                var k = key switch
                {
                    "f6" => KeyCode.F6,
                    "f7" => KeyCode.F7,
                    "f9" => KeyCode.F9,
                    "f10" => KeyCode.F10,
                    _ => KeyCode.None
                };
                if (k != KeyCode.None && Input.GetKeyDown(k)) return true;
            }
            catch { /* Input System package active: fall through */ }

            try
            {
                if (_kb == null)
                {
                    _kbType = Reflect.FindType("UnityEngine.InputSystem.Keyboard", "Keyboard");
                    if (_kbType == null) return false;
                    _kb = Reflect.GetStatic(_kbType, "current");
                }
                if (_kb == null) return false;
                var name = key + "Key";
                var btn = Reflect.Get(_kb, name, char.ToUpperInvariant(key[0]) + key.Substring(1) + "Key");
                if (btn == null) return false;
                return Reflect.Get(btn, "wasPressedThisFrame") is bool b && b;
            }
            catch { return false; }
        }

        private void ToggleHud()
        {
            _overlay.Cycle();
            _settings.Mode = _overlay.ModeName;
            _settings.Save();
            Logger.LogInfo("hud mode=" + _overlay.ModeName);
        }

        // ---------- file triggers (no hotkey needed) ----------
        private string PathsDir => Path.Combine(BepInEx.Paths.GameRootPath, RootDir);

        private void WatchRequests()
        {
            try
            {
                var req = Path.Combine(PathsDir, "probe.request");
                if (File.Exists(req)) { File.Delete(req); DoProbe(); }
                var rd = Path.Combine(PathsDir, "read.request");
                if (File.Exists(rd))
                {
                    File.Delete(rd);
                    var st = _reader.Build();
                    var outPath = Path.Combine(PathsDir, "state_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".json");
                    File.WriteAllText(outPath, st == null ? "null" : st.ToString(Newtonsoft.Json.Formatting.Indented));
                    Logger.LogInfo("read.request -> " + outPath);
                }
                var diag = Path.Combine(PathsDir, "diag.request");
                if (File.Exists(diag)) { File.Delete(diag); Logger.LogInfo("diag: " + _reader.Diagnose()); }
            }
            catch (Exception e) { Logger.LogWarning("request: " + e.Message); }
        }

        private bool SafeModeAutoProbe()
        {
            try { DoProbe(auto: true); return true; }
            catch (Exception e) { Logger.LogWarning("auto probe: " + e.Message); return false; }
        }

        private void DoProbe(bool auto = false)
        {
            try
            {
                Directory.CreateDirectory(PathsDir);
                var p = Path.Combine(PathsDir, "probe_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".txt");
                var text = _reader.Probe(p) + "\n\n### DIAG\n" + _reader.Diagnose();
                File.WriteAllText(p, text);
                Logger.LogInfo("probe -> " + p);
            }
            catch (Exception e) { Logger.LogError("probe failed: " + e); }
        }

        private void OnGUI()
        {
            try { _overlay.Draw(_reader, _bridge); }
            catch (Exception e) { Logger.LogWarning("ongui: " + e.Message); }
        }

        private void OnApplicationQuit()
        {
            try { _settings.Save(); _harmony?.UnpatchSelf(); } catch { }
        }
    }
}
