# GEMINI.md — Stock Platform (Gemini / Antigravity CLI 작업 지침)

> 이 파일은 Gemini CLI · Antigravity(`agy`)가 이 저장소에서 작업할 때 읽는 지침입니다.

---

## 0. 시작하기 전에 — 이 순서로 읽기

```text
README.md              → 구조 · 기능 · 실행 방법 · 공개/비공개(L1/L2) 등급
ROADMAP_NAS_WEB.md     → 단계별 계획 (Phase 체크리스트 · §2.4 공개 등급)
GEMINI_NEXT_TASKS.md   → 지금 할 작업과 완료된 항목 (여기 적힌 것만 구현한다)
```

- **작업 절차는 `GEMINI_NEXT_TASKS.md` 상단을 따른다** — 한 커밋 = 한 항목, 매 커밋마다 `git pull --rebase` → 검증(`pytest`·`node --check`) → 커밋 → `git push origin main`.
- 이미 완료된 Phase·항목은 `GEMINI_NEXT_TASKS.md`에 표시돼 있다. 다시 만들지 않는다.
- **공유 아이디어·도구 문서**: 새 자동화·AI 도구·공통 규칙을 참고하거나 추가할 때는 비공개 저장소 `hyosungkwon/n8n-backup`의 `ideas/README.md`를 먼저 읽는다
  (로컬 사본이 없으면 `git clone`, 있으면 `git pull`. 적용 결과와 새 아이디어는 그 문서 §3 규칙대로 반영).

---

## 1. 보안 (절대 준수)

- 이 저장소는 **공개**입니다. `.env`, 토큰, 계좌·보유 자산 금액(L2) 같은 비공개 값은 커밋하지 않습니다.
- 실제 보유·자산 금액은 공개 페이지(`docs/`)에 올리지 않고, 공개 데이터는 지표·신호·가상 모의투자(L1)까지만 둡니다.
