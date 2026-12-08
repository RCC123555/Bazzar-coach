using System;
using System.Collections.Generic;
using System.Net.Http;
using System.Text;
using System.Threading.Tasks;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace BazaarCoach
{
    internal sealed class Advice
    {
        [JsonProperty("phase_label")] public string PhaseLabel;
        [JsonProperty("phase")] public string Phase;
        [JsonProperty("context")] public string Context;
        [JsonProperty("confidence")] public string Confidence;
        [JsonProperty("verdict")] public string Verdict;
        [JsonProperty("day")] public int Day;
        [JsonProperty("gold")] public int Gold;
        [JsonProperty("prestige")] public int Prestige;
        [JsonProperty("top")] public Offer Top;
        [JsonProperty("options")] public Offer[] Options;
        [JsonProperty("normalized")] public int Normalized;
        [JsonProperty("degenerate")] public bool Degenerate;
        [JsonProperty("budget")] public JObject Budget;
        [JsonProperty("archetype")] public JObject Archetype;
    }

    internal sealed class Offer
    {
        [JsonProperty("kind")] public string Kind;
        [JsonProperty("name")] public string Name;
        [JsonProperty("name_zh")] public string NameZh;
        [JsonProperty("pct")] public int Pct;
        [JsonProperty("share")] public float Share;
        [JsonProperty("tier")] public string Tier;
        [JsonProperty("size")] public int Size;
        [JsonProperty("price")] public float? Price;
        [JsonProperty("cost")] public float? Cost;
        [JsonProperty("affordable")] public bool Affordable = true;
        [JsonProperty("reasons")] public string[] Reasons;
        [JsonProperty("pos")] public int Pos;

        public string Label => string.IsNullOrEmpty(NameZh) ? Name : NameZh;
        public string LabelEn => NameZh != null && Name != null ? Name : null;
    }

    /// <summary>Talks to the local coachd on 127.0.0.1:8765. Never blocks the game thread.</summary>
    internal sealed class Bridge
    {
        private readonly HttpClient _http = new HttpClient
        {
            BaseAddress = new Uri("http://127.0.0.1:8765"),
            Timeout = TimeSpan.FromMilliseconds(700)
        };

        private volatile Advice _latest;
        private volatile string _error;
        private long _lastOkTicks;
        private int _busy;
        private string _lastStateJson;

        public Advice Latest => _latest;
        public string Error => _error;
        public bool Online => _latest != null && (DateTime.UtcNow.Ticks - _lastOkTicks) < TimeSpan.FromSeconds(4).Ticks;

        public void PostState(string json)
        {
            if (json == null) return;
            if (json == _lastStateJson && Online) return;      // identical state: no extra advice churn
            _lastStateJson = json;
            if (System.Threading.Interlocked.Exchange(ref _busy, 1) == 1) return;
            Task.Run(() =>
            {
                try
                {
                    var content = new StringContent(json, Encoding.UTF8, "application/json");
                    var resp = _http.PostAsync("/advice", content).GetAwaiter().GetResult();
                    var body = resp.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                    if (!resp.IsSuccessStatusCode) { _error = "HTTP " + (int)resp.StatusCode; return; }
                    var adv = JsonConvert.DeserializeObject<Advice>(body);
                    _latest = adv;
                    _lastOkTicks = DateTime.UtcNow.Ticks;
                    _error = null;
                }
                catch (Exception e) { _error = e.GetType().Name; }
                finally { System.Threading.Interlocked.Exchange(ref _busy, 0); }
            });
        }

        public Task<string> Get(string path)
        {
            return Task.Run(() =>
            {
                try { return _http.GetStringAsync(path).GetAwaiter().GetResult(); }
                catch (Exception e) { _error = e.GetType().Name; return null; }
            });
        }

        public Task<string> PostJson(string path, JObject body)
        {
            return Task.Run(() =>
            {
                try
                {
                    var content = new StringContent(body.ToString(Formatting.None), Encoding.UTF8, "application/json");
                    var resp = _http.PostAsync(path, content).GetAwaiter().GetResult();
                    return resp.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                }
                catch (Exception e) { _error = e.GetType().Name; return null; }
            });
        }

        public Task<string> PostNames(Dictionary<string, string> map)
        {
            var body = new JObject { ["map"] = JObject.FromObject(map) };
            return PostJson("/names", body);
        }
    }
}
