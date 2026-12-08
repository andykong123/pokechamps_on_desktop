"""Beginner-friendly connection guide dialog for non-developer users."""

from __future__ import annotations

import customtkinter as ctk


GUIDE_SECTIONS: list[tuple[str, str]] = [
    (
        "0단계. 스마트폰 '개발자 옵션' 켜기 (최초 1회만)",
        "1. 스마트폰 [설정] 앱을 엽니다.\n"
        "2. 맨 아래 [휴대전화 정보] → [소프트웨어 정보]로 들어갑니다.\n"
        "3. [빌드번호] 항목을 7번 연속으로 빠르게 터치합니다.\n"
        "   (화면 잠금 비밀번호를 물으면 입력해 주세요.)\n"
        "4. '개발자 모드가 켜졌습니다' 메시지가 뜨면 뒤로 나와 [설정] 맨 아래의 [개발자 옵션]으로 들어갑니다.",
    ),
    (
        "방법 A. USB 케이블로 연결하기 (가장 쉬움 · 추천)",
        "1. [개발자 옵션] 안에서 [USB 디버깅] 스위치를 켭니다.\n"
        "2. 스마트폰과 PC를 USB 케이블로 연결합니다.\n"
        "3. 스마트폰 화면에 'USB 디버깅을 허용하시겠습니까?' 팝업이 뜨면\n"
        "   [이 컴퓨터에서 항상 허용]에 체크하고 [허용]을 누릅니다.\n"
        "4. 런처 상단에 내 스마트폰 모델명이 초록색으로 뜨면 준비 끝!\n"
        "   맨 아래 [▶ 포켓몬 챔피언스 실행] 버튼을 누르면 바로 시작됩니다.",
    ),
    (
        "방법 B. 와이파이 무선으로 연결하기 (Android 11 이상)",
        "※ PC와 스마트폰이 반드시 같은 와이파이(공유기)에 연결되어 있어야 합니다.\n\n"
        "1. [개발자 옵션] 안에서 [무선 디버깅] 스위치를 켜고, '무선 디버깅' 글자를 눌러 안으로 들어갑니다.\n"
        "2. [최초 1회 페어링] 화면의 [페어링 코드로 기기 페어링]을 누릅니다.\n"
        "   → 폰에 뜬 'IP 주소 및 포트'와 '6자리 코드'를 런처 첫 번째 줄에 입력하고 [페어링] 클릭!\n"
        "3. 뒤로 나와 무선 디버깅 메인 화면에 표시된 'IP 주소 및 포트'를 런처 두 번째 줄에 입력하고 [무선 연결] 클릭!\n"
        "4. 한 번 연결에 성공하면 주소가 자동 저장됩니다.\n\n"
        "💡 꿀팁 [USB→무선 전환] 버튼이란?\n"
        "   USB 선을 잠깐 꽂아둔 상태에서 [USB→무선 전환] 버튼을 누르면, 복잡한 IP 입력 없이\n"
        "   자동으로 무선 연결로 바꿔서 실행해 줍니다. 게임 창이 뜨면 USB 선을 뽑고 무선으로 즐기세요!",
    ),
    (
        "자주 묻는 질문 & 플레이 꿀팁",
        "• 폰 화면을 끄고 싶을 때: 스마트폰 물리 전원 버튼을 누르면 잠금이 걸려 PC 화면도 꺼집니다.\n"
        "  대신 게임 창 상단의 [화면 끄기] / [화면 켜기] 버튼을 누르면 잠금 없이 폰 화면만 깔끔하게 꺼집니다!\n"
        "• 한글이 안 쳐질 때: 게임 창을 클릭한 상태에서 키보드 [Alt + K]를 눌러\n"
        "  안드로이드 '물리 키보드' 설정에 한국어를 1번만 추가해 주세요. 이후 한/영 키나 Shift+Space로 전환됩니다.\n"
        "• 우클릭 튕김 방지: 실수로 우클릭을 눌러도 뒤로가기 되지 않도록 기본 차단되어 있습니다.\n"
        "  (정말 뒤로가기/홈이 필요할 때만 Shift + 우클릭 / Shift + 휠클릭)",
    ),
]


class ConnectionGuideDialog(ctk.CTkToplevel):
    """Friendly step-by-step setup guide modal for non-developer friends."""

    def __init__(self, master: ctk.CTkBaseClass) -> None:
        super().__init__(master)
        self.title("스마트폰 연결 방법 안내")
        self.geometry("620x640")
        self.minsize(540, 500)
        self.configure(fg_color="#0B1120")
        self.transient(master)
        self.grab_set()

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=18, pady=(16, 10))

        ctk.CTkLabel(
            header,
            text="포켓몬 챔피언스 PC 연결 가이드",
            font=ctk.CTkFont(family="Malgun Gothic", size=18, weight="bold"),
            text_color="#F8FAFC",
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text="처음 한 번만 설정해 두면 다음부터는 버튼 한 번으로 바로 플레이할 수 있어요.",
            font=ctk.CTkFont(family="Malgun Gothic", size=12),
            text_color="#94A3B8",
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        body = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            scrollbar_button_color="#334155",
            scrollbar_button_hover_color="#475569",
        )
        body.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        for title, content in GUIDE_SECTIONS:
            card = ctk.CTkFrame(
                body,
                fg_color="#131C31",
                border_width=1,
                border_color="#24324B",
                corner_radius=12,
            )
            card.pack(fill="x", padx=4, pady=(0, 10))

            ctk.CTkLabel(
                card,
                text=title,
                font=ctk.CTkFont(family="Malgun Gothic", size=13, weight="bold"),
                text_color="#93C5FD",
                anchor="w",
            ).pack(fill="x", padx=14, pady=(10, 6))

            ctk.CTkLabel(
                card,
                text=content,
                font=ctk.CTkFont(family="Malgun Gothic", size=12),
                text_color="#E2E8F0",
                justify="left",
                anchor="w",
                wraplength=530,
            ).pack(fill="x", padx=14, pady=(0, 12))

        ctk.CTkButton(
            self,
            text="확인 (닫기)",
            height=36,
            corner_radius=10,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(family="Malgun Gothic", size=13, weight="bold"),
            command=self.destroy,
        ).pack(fill="x", padx=18, pady=(0, 14))
