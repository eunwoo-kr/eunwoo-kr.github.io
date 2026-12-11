# 노션으로 움직이는 개인 사이트

노션 페이지 **Hi, I’m EUNWOO**(입사 지원용 복제본)를 읽어서 사이트를 만들어요.
노션에서 글을 고치면 사이트도 따라 바뀌어요(1시간마다 자동, 또는 버튼 한 번).

디자인은 SpaceX 인턴 Gebran Kastoun 님의 포트폴리오(gebran-kastoun.github.io)를 참고했어요.
큰 이름, 왼쪽 목차와 오른쪽 그림 세 장, 제목은 왼쪽·내용은 오른쪽에 두는 2단 구성,
파란색 하나만 쓰는 방식을 따랐어요. 코드와 CSS는 새로 썼어요.

## 노션 → 사이트 대응

| 노션 | 사이트 |
|---|---|
| 페이지 제목·소개 문단 | 첫 화면의 큰 이름과 소개 |
| 페이지 커버(움직이는 SVG) | 맨 위 띠 |
| `Projects` 표 | 프로젝트 목록(그림 3장씩) + 프로젝트마다 상세 페이지 |
| 프로젝트 글의 `## 제목` | 상세 페이지의 구역(왼쪽 제목, 오른쪽 내용) |
| `Me in a nutshell` 표 | Education / Experience / Software 줄 |
| `Let’s get in touch` 표 | 이메일, Interests |

새로 추가한 `##` 구역, 문단, 그림, 영상, 토글, 표도 그대로 나와요.

## 폴더

```
scripts/sync.py    노션 → content/ (글 내용 JSON + 그림·영상 내려받기)
scripts/build.py   content/ → dist/ (완성된 사이트)
assets/style.css   디자인
site.config.json   설정(노션 페이지 ID, 표마다 보여 주는 방식, 프로젝트 주소)
.github/workflows/deploy.yml   GitHub에서 1시간마다 동기화·배포
```

## 처음 한 번 할 일

1. **노션 통합 만들기**: https://www.notion.so/profile/integrations → 새 통합(내부) → 이름 아무거나 → 저장 → "내부 통합 시크릿" 복사
2. **페이지에 연결**: 노션에서 *Hi, I’m EUNWOO* 페이지 → 오른쪽 위 ••• → 연결(Connections) → 방금 만든 통합 선택
   (하위 표·프로젝트 글은 자동으로 같이 읽혀요. 원본 페이지가 아니라 복제본에 연결하세요.)
3. **내 컴퓨터에서 확인**: `.env.example`을 복사해 이름을 `.env`로 바꾸고 `NOTION_TOKEN=` 뒤에 시크릿을 붙여 넣어요.
   `.env`는 비밀번호 메모 같은 파일이라 GitHub에는 올라가지 않아요.
   그다음 터미널에서 아래 줄을 실행해요(차례로 노션 읽기 / 사이트 만들기 / 열어 보기).
   ```
   python3 scripts/sync.py && python3 scripts/build.py --local && open dist/index.html
   ```
4. **인터넷에 올리기(GitHub Pages, 무료)**
   - GitHub에 새 저장소 만들기. 이름을 `아이디.github.io`로 하면 주소가 `https://아이디.github.io`가 돼요.
   - 이 폴더를 그 저장소에 올리기(`content/`, `dist/`, `.env`는 자동으로 빠져요)
   - 저장소 Settings → Secrets and variables → Actions → New repository secret: 이름 `NOTION_TOKEN`, 값 = 시크릿
   - Settings → Pages → Source: **GitHub Actions**
   - Actions 탭 → *Notion → site* → Run workflow

## 운영

- 노션을 고치면 1시간 안에 사이트에 반영돼요. 바로 반영하려면 Actions 탭 → Run workflow.
- 동기화가 실패하면(토큰 문제, 노션 장애 등) 배포하지 않아서, 이미 올라간 사이트는 그대로 남아요.
- 그림은 WebP로 줄이고, 아이폰 영상(HEVC)은 어느 브라우저에서나 재생되게 H.264로 바꿔요.
- 이메일은 노션 `Let’s get in touch` 표에 적힌 그대로 사이트에 공개돼요.
- GitHub는 60일 동안 저장소에 변화가 없으면 자동 실행을 멈춰요. 그래서 `keepalive.yml`이 매주 월요일에
  마지막 기록이 30일을 넘었는지 보고, 넘었으면 빈 기록(파일 변화 없음)을 하나 남겨요.
  혹시 멈췄다면 Actions 탭에서 다시 켜면 돼요. 이 폴더에서 직접 고쳐 올릴 때는 먼저 `git pull`을 하세요.

## 알아 둘 점

- 노션 API는 보기(탭)에서 줄을 끌어 옮긴 순서를 알려 주지 않아요. 그래서 표의 줄 순서는
  `site.config.json`의 `row_order`(노션 화면 순서대로 적은 줄 id 목록)를 따르고,
  거기 없는 새 줄은 만든 순서대로 맨 아래에 붙어요. 노션에서 줄을 끌어 순서를 바꾸면 `row_order`도 같이 바꿔요.
  프로젝트는 `날짜` 최신순이에요.
- 노션 보기 이름(예: Industry → *Experience*)과 위쪽 메뉴 이름은 `site.config.json`에서 바꿔요.
- 맨 위 소개 오른쪽 칸에는 상만 나와요(`hero.facts`). 학교(Education 표 첫 줄)도 넣으려면 `["awards", "education"]`처럼 적어요.
- 프로젝트 카드에는 글 속 그림 두 장이 먼저 나오고 노션 `커버`가 마지막에 나와요(`cover_last: true`).
  `cover_last`를 지우면 `커버`가 맨 앞으로 와요. `커버`는 칸을 꽉 채우고, 세로로 긴 포스터는 위쪽(대회 이름)이 보여요.
  프로젝트마다 다르게 하려면 `site.config.json`의 `cover_position`에 `top`·`center`·`bottom`(뒤에 ` zoom`을 붙이면 10% 확대)을 적어요.
- 링크를 메신저에 붙였을 때 뜨는 미리보기 그림은 `assets/og.jpg`(1200×630)예요. `site.og_image`에서 바꿔요.
- 영상이 재생되기 전에 보이는 정지 장면은 0.5초 지점이에요. 다른 순간을 쓰려면 `poster_at`에
  `"영상 파일 이름(확장자 빼고)": 초`를 적어요.
- 글 속 그림은 누르면 크게 볼 수 있어요(`assets/site.js`).
- 프로젝트 주소(`projects/amet-2026/` 등)는 `site.config.json`의 `slugs`에서 정해요.
  새 프로젝트는 제목에서 영문만 따서 자동으로 만들어요.
- 나만의 도메인은 저장소 Settings → Pages → Custom domain에서 연결할 수 있어요.
