"""이미 만든 주차에서 컷 한 장만 다시 뽑는다 (크레딧 2).

왜 필요한가 — 반려는 보통 한 장에서 난다("목요일에 발은 안보이게 해줘"). 그런데
weekly_generate 의 REGEN=1 은 그 주 8장을 통째로 다시 만들어 16크레딧을 쓴다.
멀쩡한 7장까지 버리는 셈이라, 한 장짜리 교체 경로를 따로 둔다.

하는 일: 지정한 요일·순번의 컷을 새 앵글로 다시 생성해서 같은 파일명에 덮고,
발행용 JPEG 을 올려 pending_posts.json 의 image_url 까지 바꾼다. 캡션은 건드리지 않는다.

사용:
  DAY=Thursday SLOT=1 ANGLE=ang_stretch_in_hand python3 regen_one.py
  DRY=1 ... 로 부르면 프롬프트만 찍고 크레딧을 쓰지 않는다.
옵션: SETUP=<setups 키> 로 방도 바꾼다(기본은 그 날 쓰던 방 그대로).
"""
import json
import os
import urllib.request

from tt_publish import Mcp, access_token, BASE
from weekly_generate import (build_snap_prompt, medias_for, model_for,
                             to_web_jpeg, upload_bytes, log)


def upload_pose_ref(mcp, path):
    """자세 참조 사진을 올려 media_id 를 돌려준다.

    2026-11-02: 밴드를 '양손으로 당기는' 자세를 말로만 적어 두 번 연속 실패했다
    (한 번은 손등에 걸고, 한 번은 팔뚝에 감았다). 제품 생김새를 Element 로 해결한 것과
    같은 방법으로, 자세도 실제 사진을 참조로 넣는다. 사이트 상세페이지 Key Point 02 컷.
    """
    with open(path, "rb") as f:
        data = f.read()
    up = mcp.tool("media_upload", {"filename": os.path.basename(path),
                                   "content_type": "image/jpeg"})["uploads"][0]
    req = urllib.request.Request(up["upload_url"], data=data, method="PUT",
                                 headers={"Content-Type": "image/jpeg",
                                          "User-Agent": "curl/8.7.1"})
    with urllib.request.urlopen(req, timeout=180) as r:
        if r.status != 200:
            raise RuntimeError(f"자세 참조 업로드 실패 {r.status}")
    mcp.tool("media_confirm", {"type": "image", "media_id": up["media_id"]})
    return up["media_id"]

LIB_PATH = os.path.join(BASE, "weekly_prompts.json")
PENDING_PATH = os.path.join(BASE, "pending_posts.json")
DRY = os.environ.get("DRY") == "1"


def main():
    day = os.environ["DAY"]
    slot = int(os.environ.get("SLOT", "1"))          # 1부터 — 노트에 보이는 순서와 같다
    angle = os.environ["ANGLE"]

    lib = json.load(open(LIB_PATH, encoding="utf-8"))
    plan = json.load(open(PENDING_PATH, encoding="utf-8"))
    post = plan["posts"][day]

    # 이미 나간 날은 다시 만들지 않는다 — 올라간 사진과 저장소가 어긋나면 추적이 안 된다.
    if post.get("ig_posted") or post.get("tiktok_posted"):
        log(f"{day} 는 이미 발행됐다 — 교체하지 않는다")
        return 1

    images = post["images"]
    if not 1 <= slot <= len(images):
        log(f"{day} 는 {len(images)}장뿐이다 — SLOT={slot} 없음")
        return 1

    # 제품키는 파일명 뒤쪽에 들어 있다: thu_1_band.jpg → band
    fname = os.path.basename(images[slot - 1]["path"])
    pk = fname[:-4].split("_", 2)[2]
    if pk not in lib["products"]:
        log(f"파일명에서 제품을 못 읽었다: {fname}")
        return 1

    # 방·소품·그림자는 그 날 쓰던 것을 그대로 쓴다 — 한 장만 다른 방이면 캐러셀이 어긋난다.
    # 2026-12-08: plan["day_plan"] 을 읽고 있었는데 그런 키는 없다. 실제 기록은
    # history 의 마지막 주차 days 에 요일 순서(화·목·일)로 들어 있다. 그래서 여태
    # 모든 재생성이 소품과 그림자를 조용히 버렸고 — 바로 이 주석이 막으려던 일이다 —
    # 교체한 한 장만 소품 없는 맨 방으로 나와 캐러셀이 어긋났다.
    rec = {}
    weeks = plan.get("history") or []
    if weeks:
        last = weeks[-1]
        # 이번 주 기록인지 확인한다. 어긋나면 남의 주차 소품을 끌어오는 게 더 나쁘다.
        if last.get("week_of") == plan.get("week_of"):
            days = last.get("days") or []
            idx = {"Tuesday": 0, "Thursday": 1, "Sunday": 2}.get(day)
            if idx is not None and idx < len(days):
                rec = days[idx]
        else:
            log(f"history 마지막 주차({last.get('week_of')})가 이번 주({plan.get('week_of')})와 "
                "달라 소품·그림자는 안 가져온다")
    setup = os.environ.get("SETUP") or rec.get("setup")
    # 2026-11-30 "맨날 소품이 어떻게 똑같냐" — 반려 사유가 방이 아니라 소품일 때가 있다.
    # 그때 소품만 갈아끼울 수 있어야 한다. 비우면 종전처럼 그 날 쓰던 것을 그대로 쓴다.
    props = os.environ.get("PROPS") or rec.get("props")
    shadow = os.environ.get("SHADOW") or rec.get("shadow")
    if not setup:
        # day_plan 이 없던 주차 — 훅 문구 앞머리가 방 이름이다.
        head = post.get("hook", "").split(" / ")[0].strip()
        setup = next((k for k, v in lib["setups"].items() if v["hook"] == head), None)
        if not setup:
            log(f"방을 못 찾았다. SETUP=<키> 로 지정하라. 훅: {post.get('hook')}")
            return 1
        log(f"day_plan 기록이 없어 훅에서 방을 찾았다: {setup}")

    prompt = build_snap_prompt(lib, pk, setup, angle, props, shadow)
    log(f"{day} {slot}번째 컷 교체 — 제품 {pk} / 방 {setup} / 앵글 {angle}")
    print("\n--- 프롬프트 ---\n" + prompt + "\n----------------\n", flush=True)
    if DRY:
        log("DRY=1 — 생성하지 않았다 (크레딧 0)")
        return 0

    mcp = Mcp(access_token())
    bal = mcp.tool("balance", {}).get("credits")
    log(f"생성 전 잔액 {bal}")
    if bal is not None and bal < 2:
        log("크레딧 부족 — 중단")
        return 1

    params = {"model": model_for(lib, pk), "aspect_ratio": "4:5", "resolution": "2k",
              "prompt": prompt}
    med = medias_for(lib, pk)
    ref = os.environ.get("POSE_REF")
    if ref:
        mid = upload_pose_ref(mcp, os.path.join(BASE, ref))
        med = (med or []) + [{"value": mid, "role": "image"}]
        log(f"자세 참조 사진 첨부: {ref}")
    if med:
        params["medias"] = med
    job = mcp.tool("generate_image_batch", {"requests": [{"index": 0, "params": params}]})["jobs"][0]

    url = None
    pending = [{"index": 0, "job_id": job["job_id"]}]
    for _ in range(40):                                  # 최대 약 10분
        r = mcp.tool("jobs_wait", {"jobs": pending, "timeout_seconds": 15})
        j = r["jobs"][0]
        if j["status"] == "completed" and j.get("result_url"):
            url = j["result_url"]
            break
        if j["status"] in ("failed", "canceled"):
            log(f"생성 실패: {j['status']}")
            return 1
    if not url:
        log("시간 초과 — 결과를 못 받았다")
        return 1

    # 인스타 8MB 한도 때문에 발행에 쓰는 URL 은 반드시 1080px JPEG 이다.
    jpeg = to_web_jpeg(url)
    out = os.path.join(BASE, "images", plan["week_of"], fname)
    with open(out, "wb") as f:
        f.write(jpeg)
    images[slot - 1]["image_url"] = upload_bytes(mcp, jpeg, fname)

    # 훅에도 바뀐 앵글을 반영한다 — 노트에서 어떤 구도인지 읽히는 유일한 줄이다.
    hooks = post.get("hook", "").split(" / ")
    if len(hooks) >= 4:
        shots = [h.strip() for h in hooks[3].split(",")]
        if slot <= len(shots):
            shots[slot - 1] = lib["angles"][angle]["hook"]
            post["hook"] = " / ".join(hooks[:3] + [", ".join(shots)])

    json.dump(plan, open(PENDING_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    after = mcp.tool("balance", {}).get("credits")
    log(f"교체 완료: {fname} (잔액 {bal} → {after})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
