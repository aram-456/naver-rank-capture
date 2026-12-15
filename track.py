"""발행글 기록 시트(헤어온·강남스마트신경과): 발행(예약) 시각이 지난 글을 24시간 동안 네이버 노출 순위 체크 + 캡처 (GitHub Actions, 30분마다)

- 대상 규칙은 Apps Script targets_()에 있음: B열 일시 기준, F열 무관, 24시간 지나도 한 번도 체크 안 된 글은 누락 보정
- SHARD/SHARDS 환경변수로 대상을 행 번호 기준으로 나눠 여러 러너가 동시에 체크

- 시트·드라이브 읽기/쓰기는 Apps Script 웹앱(WEBAPP_URL, WEBAPP_KEY)이 처리
- 통합검색 순위를 확인하고(카페 글만 카페탭도), 노출되면 매번 캡처를 드라이브에 저장. 블로그탭은 2026-12-15부터 추적 안 함
- 시트에는 가장 좋은 순위일 때만 순위·캡처 링크·확인 일시를 덮어씀 (Apps Script 쪽에서 비교)
- 순위 계산·캡처 방식은 newkick-viral 체커(check_viral.py)와 같음
- 공개 저장소이므로 로그에는 키워드·업체명을 남기지 않음 (행 번호와 순위만)
"""
import base64, datetime, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

WEBAPP = os.environ.get("WEBAPP_URL", "").strip()
KEY = os.environ.get("WEBAPP_KEY", "").strip()
SHARD = int(os.environ.get("SHARD", "0") or 0)
SHARDS = int(os.environ.get("SHARDS", "1") or 1)
KST = datetime.timezone(datetime.timedelta(hours=9))
UA_PC = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
TAB_SSC = {"블로그": "tab.blog.all", "카페": "tab.cafe.all"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def call(data=None, tries=3):
    for i in range(tries):
        try:
            if data is None:
                req = urllib.request.Request(WEBAPP + "?key=" + urllib.parse.quote(KEY) + f"&shard={SHARD}&of={SHARDS}", headers={"User-Agent": "track-bot"})
            else:
                body = json.dumps(dict(data, key=KEY), ensure_ascii=False).encode()
                req = urllib.request.Request(WEBAPP, data=body, method="POST", headers={"content-type": "application/json", "User-Agent": "track-bot"})
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.loads(r.read().decode() or "{}")
            if out.get("error"):
                raise RuntimeError("웹앱 오류: " + str(out["error"]))
            return out
        except Exception as e:
            if i == tries - 1:
                raise
            log("웹앱 재시도", str(e).splitlines()[0][:120])
            time.sleep(5 * (i + 1))


def link_key(u):
    u = urllib.parse.unquote(u or "")
    m = re.search(r"blog\.naver\.com/(?!PostView)([A-Za-z0-9_-]+)/(\d+)", u) or re.search(r"blogId=([A-Za-z0-9_-]+).*?logNo=(\d+)", u)
    if m:
        return "blog", m.group(1), m.group(2)
    m = (re.search(r"cafe\.naver\.com.*?clubid=(\d+).*?articleid=(\d+)", u, re.I)
         or re.search(r"cafe\.naver\.com/(?:ca-fe/(?:web/)?cafes/|f-e/cafes/)(\d+)/articles/(\d+)", u)
         or re.search(r"cafe\.naver\.com/([A-Za-z0-9_-]+)/(\d+)", u))
    if m:
        return "cafe", m.group(1), m.group(2)
    return None, None, None


def safe_name(s):
    return re.sub(r'[\\/:*?"<>|#~]+', "_", str(s)).strip()


# ---------- 검색 화면 분석 (newkick-viral checker/check_viral.py 와 동일) ----------
BLOCKED = """() => { const t = document.body ? document.body.innerText : '';
  return { blocked: /자동입력 방지|비정상적인 (접근|검색)|보안 확인|captcha/i.test(t), results: !!document.querySelector('#main_pack') }; }"""

ANALYZE = r"""([area, kind, no, dbg]) => {
  const mp = document.querySelector('#main_pack'); if (!mp) return { error: 'no_main' };
  const art = h => { let m = h.match(/blog\.naver\.com\/(?!PostView)([^/?#]+)\/(\d+)/) || h.match(/blogId=[^&]+.*?logNo=(\d+)/);
    if (m) return 'blog:' + (m[2] || m[1]);
    m = h.match(/cafe\.naver\.com\/(?:ca-fe\/cafes\/\d+\/articles\/|f-e\/cafes\/\d+\/articles\/|[^/?#]+\/)(\d+)/) || h.match(/[?&]articleid=(\d+)/i);
    return m ? 'cafe:' + m[1] : null; };
  const target = kind + ':' + no;
  // 광고: 파워링크·파워콘텐츠·브랜드 콘텐츠·관련 광고·AI 브리핑·플레이스(지도) 모듈 / 광고 리다이렉트 링크(ader.naver.com 등)
  const AD_CLS = '[class*="power_link"],[class*="sp_power"],[class*="nad_"],[data-ad],[class*="ad_section"],[class*="power-contents"],[class*="power_contents"],[class*="powercontent"],[class*="api_ad"],#place-app-root,[id^="place-app"]';
  const AD_HREF = /ader\.naver\.com|adcr\.naver\.com|ad\.search\.naver\.com/;
  const AD_HEAD = /(관련 광고|AI 브리핑|파워콘텐츠|브랜드 콘텐츠)/;
  const adEl = el => !!el.closest(AD_CLS) || AD_HREF.test(el.href || '') || AD_HEAD.test((el.closest('section,div.api_subject_bx')?.querySelector('h2,h3')?.innerText) || '');
  const labelAd = u => [...u.querySelectorAll('span,em,i,strong,b,p,div')].some(n => n.children.length === 0 && /^(광고|파워콘텐츠|AD)$/i.test((n.innerText || '').trim()));
  const keysIn = el => { const s = new Set(); for (const x of el.querySelectorAll('a[href]')) { const k = art(x.href); if (k) s.add(k); } return s; };
  const unitOf = a => { let el = a, last = a; while (el.parentElement && el.parentElement !== mp) { const p = el.parentElement; if (p.offsetHeight > 1100 || keysIn(p).size > 1) break; last = p; el = p; } return last; };
  const adUnit = u => !!u.querySelector('a[href*="ader.naver.com"],a[href*="adcr.naver.com"]') || labelAd(u) || !!u.closest(AD_CLS);
  const anchors = [...mp.querySelectorAll('a[href]')].filter(a => a.getClientRects().length > 0);
  const SKIP = /search\.naver\.com|help\.naver|nid\.naver|keep\.naver|pstatic\.net|map\.naver\.com|place\.naver\.com|booking\.naver\.com|naver\.me/;
  // 통합 순위는 '웹 문서 · 블로그 글 · 카페 글'만 한 칸씩 센다. 뉴스·클립·숏텐츠·지식iN·인플루언서 같은 묶음 모듈은 세지 않는다.
  const hasFds = !!mp.querySelector('.fds-web-doc-root');
  const items = [], seen = new Set(), webSeen = new Set(), dbgList = [];
  for (const a of anchors) {
    const h = a.href; if (!/^https?:/.test(h)) continue;
    const k = art(h);
    if (k) {
      if (area !== '통합' && !k.startsWith(kind + ':')) continue;
      if (seen.has(k)) continue; seen.add(k);
      if (adEl(a) || adUnit(unitOf(a))) { if (dbg) dbgList.push('AD ' + k); continue; }
      items.push(k); if (dbg) dbgList.push(k); continue;
    }
    if (area !== '통합') continue;
    if (adEl(a) || SKIP.test(h)) continue;
    let host = ''; try { host = new URL(h).hostname; } catch (e) { continue; }
    if (/(^|\.)(blog|cafe)\.naver\.com$/.test(host)) continue;       // 블로그·카페 프로필/홈 링크는 결과가 아님
    const root = a.closest('.fds-web-doc-root');
    if (root) { if (webSeen.has(root)) continue; webSeen.add(root); if (root.querySelector('a[href*="ader.naver.com"]') || labelAd(root)) continue; items.push('web:' + host); if (dbg) dbgList.push('web:' + host); continue; }
    if (hasFds) continue;                                           // 현재 통합검색 구조에서는 웹 문서가 아닌 일반 링크(뉴스·클립·지식iN 등)는 순위에 넣지 않음
    if ((a.innerText || '').trim().length < 10) continue;
    const u = h.replace(/[?#].*$/, ''); if (seen.has(u)) continue; seen.add(u);
    items.push('x:' + host); if (dbg) dbgList.push('x:' + host);
  }
  const i = items.indexOf(target);
  return { rank: i >= 0 ? i + 1 : null, total: items.length, dbg: dbgList.slice(0, 40) };
}"""

MARK = r"""([kind, no, label]) => {
  const mp = document.querySelector('#main_pack');
  const re = kind === 'blog' ? new RegExp('blog\\.naver\\.com/[^/?#]+/' + no + '(?![0-9])|logNo=' + no + '(?![0-9])') : new RegExp('/' + no + '(?![0-9])|articleid=' + no + '(?![0-9])', 'i');
  const a = [...mp.querySelectorAll('a[href]')].find(e => e.getClientRects().length > 0 && re.test(e.href) && (kind !== 'cafe' || /cafe\.naver\.com/.test(e.href)));
  if (!a) return null;
  let card = a.closest('li');
  if (!card || card.offsetHeight > 900) { let el = a; while (el.parentElement && el.offsetHeight < 140 && el.parentElement !== mp) el = el.parentElement; card = el; }
  card.scrollIntoView({ block: 'center', behavior: 'instant' });
  const r = card.getBoundingClientRect();
  const fr = document.createElement('div');
  fr.style.cssText = `position:absolute;left:${r.left + scrollX - 4}px;top:${r.top + scrollY - 4}px;width:${r.width + 8}px;height:${r.height + 8}px;border:4px solid #e60000;box-sizing:border-box;z-index:2147483646;pointer-events:none`;
  const t = document.createElement('div'); t.textContent = label;
  t.style.cssText = 'position:absolute;top:0;right:0;background:#e60000;color:#fff;font:bold 15px sans-serif;padding:4px 10px;border-radius:0 0 0 8px';
  fr.appendChild(t); document.body.appendChild(fr);
  const m = mp.getBoundingClientRect();
  return { left: Math.max(0, Math.min(m.left, r.left) - 12), right: Math.min(innerWidth, Math.max(m.right, r.right) + 12), h: innerHeight };
}"""

CLEAN = r"""() => { for (const p of [/웨일을\s*설치하세요/, /브라우저를\s*업데이트하세요/]) {
  const all = [...document.querySelectorAll('body *')].filter(el => p.test(el.textContent || ''));
  for (const leaf of all.filter(el => ![...el.children].some(c => p.test(c.textContent || '')))) {
    let x = leaf; while (x.parentElement && x.parentElement !== document.body && !x.parentElement.querySelector('input,textarea,form') && (x.parentElement.textContent || '').trim().length < 160) x = x.parentElement;
    x.style.setProperty('display', 'none', 'important'); } } }"""


class Searcher:
    def __init__(self, pw):
        self.pw = pw
        self.br = None
        self.open()

    def open(self):
        if self.br:
            try:
                self.br.close()
            except Exception:
                pass
        self.br = self.pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run"])
        ctx = self.br.new_context(locale="ko-KR", timezone_id="Asia/Seoul", viewport={"width": 1280, "height": 1000}, user_agent=UA_PC)
        ctx.set_default_timeout(45000)
        ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in ("media", "font") else r.continue_())
        self.page = ctx.new_page()

    def search(self, query, area, kind, no):
        """-> rank(없으면 None)"""
        url = "https://search.naver.com/search.naver?query=" + urllib.parse.quote(query)
        if area in TAB_SSC:
            url += "&ssc=" + TAB_SSC[area]
        for attempt in (1, 2, 3):
            try:
                pg = self.page
                pg.goto(url, wait_until="domcontentloaded")
                try:
                    pg.wait_for_load_state("networkidle", timeout=12000)
                except Exception:
                    pass
                b = pg.evaluate(BLOCKED)
                if b["blocked"] or not b["results"]:
                    raise RuntimeError("검색 결과 화면 확인 실패 (접근 제한 또는 화면 변경)")
                steps = 6 if area in TAB_SSC else 10        # 탭은 30위까지, 통합은 끝까지 불러오기
                for _ in range(steps):
                    pg.evaluate("window.scrollBy(0, 1400)")
                    pg.wait_for_timeout(350)
                pg.evaluate("window.scrollTo(0, 0)")
                pg.wait_for_timeout(300)
                r = pg.evaluate(ANALYZE, [area, kind, no])
                if r.get("error"):
                    raise RuntimeError(r["error"])
                return r.get("rank")
            except Exception as e:
                log(f"    검색 실패 {attempt}: {query} / {area}: {str(e).splitlines()[0]}")
                if attempt == 3:
                    raise
                time.sleep(4 * attempt)
                self.open()

    def capture(self, kind, no, label):
        pg = self.page
        try:
            pg.evaluate(CLEAN)
        except Exception:
            pass
        box = pg.evaluate(MARK, [kind, no, label])
        if not box:
            return None
        pg.wait_for_timeout(400)
        return pg.screenshot(type="png", clip={"x": box["left"], "y": 0, "width": box["right"] - box["left"], "height": box["h"]})


def label_of(area, rank):
    return f"통합 {rank}번째" if area == "통합" else f"{area}탭 {rank}위"


def main():
    if not (WEBAPP and KEY):
        sys.exit("WEBAPP_URL / WEBAPP_KEY 가 필요해요")
    d = call()
    targets = d.get("targets", [])
    if d.get("issues"):
        log("확인 필요(체크 제외):", ", ".join(str(c["row"]) + "행 " + c.get("why", "") for c in d["issues"]))
    if SHARDS > 1:
        log(f"분할 {SHARD + 1}/{SHARDS}")
    if len(sys.argv) > 1 and sys.argv[1] == "count":
        log(f"대상 {len(targets)}건")
        gh = os.environ.get("GITHUB_OUTPUT")
        if gh:
            with open(gh, "a") as f:
                f.write(f"n={len(targets)}\n")
        return
    log(f"대상 {len(targets)}건")
    if not targets:
        return
    from playwright.sync_api import sync_playwright
    ok = err = 0
    with sync_playwright() as pw:
        s = Searcher(pw)
        for t in targets:
            kind, _, no = link_key(t["link"])
            if not kind:
                log(f"- {t['row']}행: 링크에서 글 번호를 찾지 못함")
                continue
            tab = "카페" if kind == "cafe" else "블로그"
            res = {"row": t["row"], "no": t["no"], "kw": safe_name(t["kw"]), "link": t["link"]}
            ranks = []
            try:
                areas = (("통합", "tong"),) if kind == "blog" else (("통합", "tong"), (tab, "tab"))   # 블로그탭은 추적 안 함 (2026-12-15~)
                for area, key in areas:
                    rank = s.search(t["kw"], area, kind, no)
                    x = {"rank": rank}
                    if rank:
                        png = s.capture(kind, no, label_of(area, rank))
                        if png:
                            now = datetime.datetime.now(KST)
                            x["name"] = f"{safe_name(t['no'])}_{safe_name(t['kw'])}_{'통합' if area == '통합' else tab}_{rank}_{now.strftime('%Y%m%d_%H%M')}.png"
                            x["png"] = base64.b64encode(png).decode()
                    res[key] = x
                    ranks.append(f"{'통합' if area == '통합' else '탭'} {rank or '-'}")
                res["checked"] = int(time.time() * 1000)
                r = call(res)
                log(f"- {t['row']}행{' (누락 보정)' if t.get('catchup') else ''}: {' / '.join(ranks)} -> 캡처 {r.get('saved', 0)}장, 시트 {','.join(r.get('changed', [])) or '변경 없음'}")
                ok += 1
            except Exception as e:
                err += 1
                log(f"- {t['row']}행 오류: {str(e).splitlines()[0][:150]}")
        try:
            s.br.close()
        except Exception:
            pass
    log(f"끝: 정상 {ok} · 오류 {err}")
    if err and err >= max(1, ok):
        sys.exit(1)


if __name__ == "__main__":
    main()
