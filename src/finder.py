"""심즈 4 모드 파일(.package, .ts4script) 내부의 바이너리/아카이브 메타데이터(LlamaLogic 매니페스트,
XML Tuning 식별자, Python 바이트코드 내장 URL, 제작자 태그 등)를 직접 추출하고,
스마트 파일명/폴더명 분석 및 웹 검색 스니펫 랭킹을 결합하여 실제 공식 배포 페이지를 찾는 엔진입니다.
"""

import copy
import datetime
import email.utils
import html
import json
import re
import struct
import threading
import time
import unicodedata
import urllib.parse
import zipfile
import zlib
from pathlib import Path
from typing import Dict, Any, List, Tuple, Optional
from bs4 import BeautifulSoup
from requests.structures import CaseInsensitiveDict

from src.utils import (
    NetworkSecurityError,
    SafeHttpsSession,
    collapse_dotted_acronyms,
    is_allowed_download_url,
    is_auxiliary_non_mod_archive,
    is_valid_https_url,
    log_security_warning,
    normalize_mod_filename_key,
    safe_https_get,
    validate_https_url,
)

try:
    import warnings
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except Exception:
    pass

# ==============================================================================
# 1. 핵심 코어 모드 카탈로그 (전용 업데이터 및 대표 통합 모드)
# ==============================================================================
KNOWN_CATALOG = [
    {
        "keywords": ["mc_woohoo", "mcwoohoo", "mc woohoo"],
        "name": "MC Woohoo (MCCC Module)",
        "creator": "Deaderpool",
        "mod_title": "MC Woohoo",
        "version": "2026.6.0",
        "links": [
            ("공식 다운로드 페이지 (MC Woohoo MediaFire)", "Deaderpool MCCC Downloads (MC Woohoo)", "https://deaderpool-mccc.com/downloads.html"),
            ("Patreon", "Deaderpool Patreon", "https://www.patreon.com/mccc_deaderpool")
        ]
    },
    {
        "keywords": [
            "mccc", "mc command center", "mc_cmd_center", "deaderpool",
            "mc_career", "mc_cas", "mc_cheats", "mc_cleaner", "mc_clubs",
            "mc_control", "mc_dresser", "mc_gedcom", "mc_occult",
            "mc_population", "mc_pregnancy", "mc_settings", "mc_tuner",
        ],
        "name": "MC Command Center (MCCC)",
        "creator": "Deaderpool",
        "mod_title": "MC Command Center (MCCC)",
        "version": "2026.6.0",
        "links": [
            ("공식 다운로드 페이지", "Deaderpool MCCC Downloads", "https://deaderpool-mccc.com/downloads.html"),
            ("Patreon", "Deaderpool Patreon", "https://www.patreon.com/mccc_deaderpool")
        ]
    },
    {
        "keywords": [
            "turbodriver_wickedwhims_scripts.ts4script",
            "turbodriver_wickedwhims_tuning.package",
            "turbodriver_wickedwhims",
            "wickedwhims_scripts",
            "wickedwhims_tuning",
            "wickedwhims.ts4script",
            "wickedwhims.package",
        ],
        "name": "WickedWhims",
        "creator": "TURBODRIVER",
        "mod_title": "WickedWhims",
        "version": "185k",
        "requires_option_modal": True,
        "option_modal_mode": "ww_channel",
        "option_modal_prompt": "WickedWhims 배포 버전을 선택해 주세요. (무료 버전 v185k 자동 업데이트 / 선배포 버전 v187.18 수동 다운로드)",
        "option_presets": [
            {
                "file_name": "ww_channel:free",
                "channel": "free",
                "label": "무료 버전 (Wicked.cc v185k · 자동 업데이트)",
                "description": "공식 무료 배포판(v185k) 기준으로 버전을 비교하고 자동 업데이트를 활성화합니다.",
            },
            {
                "file_name": "ww_channel:paid",
                "channel": "paid",
                "label": "선배포 버전 (Patreon v187.18 · 수동 다운로드)",
                "description": "Patreon 선배포 버전(v187.18) 기준으로 자동 다운로드를 실행하지 않고 '수동 확인' 상태를 유지합니다.",
            },
        ],
        "release_notes": "WickedWhims 무료 공개 배포판(v185k) · 자동 업데이트 지원",
        "links": [
            ("Wicked.cc (공식)", "WickedWhims - WickedCC | TURBODRIVER", "https://wicked.cc/mods/TURBODRIVER/wickedwhims"),
            ("Itch.io", "TURBODRIVER Itch.io", "https://turbodriver.itch.io/wickedwhims")
        ],
        "paid_version": "187.18",
        "paid_links": [
            ("Patreon (선배포)", "WickedWhims v187.18 | TURBODRIVER", "https://www.patreon.com/wickedwoohoo/posts/wickedwhims-v187-134827399"),
            ("Patreon 채널", "TURBODRIVER Official Patreon", "https://www.patreon.com/wickedwoohoo")
        ],
    },
    {
        "keywords": [
            "turbodriver_wonderfulwhims_scripts.ts4script",
            "turbodriver_wonderfulwhims_tuning.package",
            "wonderfulwhims",
            "turbodriver_wonderfulwhims",
            "wonderfulwhims_scripts",
            "wonderfulwhims_tuning",
        ],
        "name": "WonderfulWhims",
        "creator": "TURBODRIVER",
        "mod_title": "WonderfulWhims",
        "version": "v60",
        "links": [
            ("Itch.io (공식)", "WonderfulWhims | TURBODRIVER", "https://turbodriver.itch.io/wonderfulwhims"),
            ("공식 웹사이트", "WonderfulWhims Official", "https://wonderfulwhims.com/")
        ]
    },
    {
        "keywords": [
            "more_cas_columns_(3_columns).package",
            "more_cas_columns_(4_columns).package",
            "more_cas_columns_(5_columns).package",
            "more_cas_columns_(6_columns).package",
            "more_cas_columns_(3_columns)",
            "more_cas_columns_(4_columns)",
            "more_cas_columns_(5_columns)",
            "more_cas_columns_(6_columns)",
            "more_cas_columns",
            "more columns in cas",
        ],
        "name": "More Columns in CAS",
        "creator": "Weerbesu",
        "mod_title": "More Columns in CAS",
        "version": "1.38",
        "requires_option_modal": True,
        "option_modal_prompt": "CAS(심 만들기) 화면에 표시할 열 개수 옵션을 선택해 주세요. (동시 설치 불가 · 1개 선택)",
        "option_presets": [
            {"file_name": "More_CAS_Columns_(3_Columns).package", "label": "3열 (3 Columns)"},
            {"file_name": "More_CAS_Columns_(4_Columns).package", "label": "4열 (4 Columns)"},
            {"file_name": "More_CAS_Columns_(5_Columns).package", "label": "5열 (5 Columns)"},
            {"file_name": "More_CAS_Columns_(6_Columns).package", "label": "6열 (6 Columns)"},
        ],
        "links": [
            ("Patreon (공식)", "More Columns in CAS | Weerbesu", "https://www.patreon.com/weerbesu/posts/more-columns-in-27751117"),
            ("Patreon 채널", "Weerbesu Official Patreon", "https://www.patreon.com/weerbesu")
        ]
    },
    {
        "keywords": ["ui_cheats_extension", "ui cheats extension"],
        "name": "UI Cheats Extension",
        "creator": "Weerbesu",
        "mod_title": "UI Cheats Extension",
        "version": "1.59.1",
        "links": [
            ("Patreon (공식)", "UI Cheats Extension | Weerbesu", "https://www.patreon.com/weerbesu/posts/ui-cheats-v1-59-26240068"),
            ("Patreon 채널", "Weerbesu Official Patreon", "https://www.patreon.com/weerbesu")
        ]
    },
    {
        "keywords": ["xoox", "icon cas organizer", "xoox_studio"],
        "name": "[XOOX] Icon CAS Organizer",
        "creator": "XOOX",
        "mod_title": "Icon CAS Organizer",
        "version": "1.1",
        "links": [
            ("Patreon (공식)", "[XOOX] Icon CAS Organizer v1.1", "https://www.patreon.com/XOOX_studio/posts/icon-cas-v1-1-171172167"),
            ("Patreon 채널", "XOOX Studio Patreon", "https://www.patreon.com/XOOX_studio")
        ]
    },
    {
        "keywords": ["kiss-n-grind", "kiss_n_grind", "kiss n grind"],
        "name": "[UTOPYA] Kiss-n-Grind Mod",
        "creator": "UTOPYA",
        "mod_title": "Kiss-n-Grind Mod",
        "version": "1.9.9",
        "links": [
            ("Patreon (공식)", "Kiss-n-Grind 1.9.9 | Provocative Grind | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/kiss-n-grind-1-9-131081267"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] wave-n-grind mod a0.5.package",
            "[utopya] wave-n-grind mod",
            "[utopya] wave-n-grind",
            "wave-n-grind mod",
            "wave-n-grind",
            "wave_n_grind",
            "wave n grind",
            "wave and grind",
            "wave_and_grind",
            "waveandgrind",
        ],
        "name": "Wave and Grind",
        "creator": "UTOPYA",
        "mod_title": "Wave and Grind",
        "override_mod_title": True,
        "version": "a0.5",
        "links": [
            ("Patreon (공식)", "Wave and Grind a0.5 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/kiss-and-grind-115299392"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] passionate gifts mod 0.8.package",
            "[utopya] passionate gifts mod",
            "[utopya] passionate gifts",
            "[utopya] passionate gift",
            "utopya_passionate_gifts",
            "utopya_passionate_gift",
            "passionate gifts mod",
            "passionate gift mod",
            "passionate gifts",
            "passionate_gifts",
            "passionategifts",
            "passionate gift",
            "passionate_gift",
            "passionategift",
        ],
        "name": "Passionate Gift",
        "creator": "UTOPYA",
        "mod_title": "Passionate Gift",
        "override_mod_title": True,
        "version": "0.8",
        "links": [
            ("Patreon (공식)", "Passionate Gift 0.8 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/passionate-gift-151330104"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] passionate affection mod 0.1.package",
            "[utopya] passionate affection mod",
            "[utopya] passionate affection",
            "utopya_passionate_affection",
            "passionate affection mod",
            "passionate affection",
            "passionate_affection",
            "passionateaffection",
        ],
        "name": "Passionate Affection",
        "creator": "UTOPYA",
        "mod_title": "Passionate Affection",
        "override_mod_title": True,
        "version": "0.1",
        "links": [
            ("Patreon (공식)", "Passionate Affection 0.1 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/passionate-gift-151330104"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] functional handbag mod 0.2.2.package",
            "[utopya] functional handbag mod",
            "[utopya] functional handbag",
            "utopya_functional_handbag",
            "functional handbag mod",
            "functional handbag",
            "functional_handbag",
            "functionalhandbag",
        ],
        "name": "Functional Handbag",
        "creator": "UTOPYA",
        "mod_title": "Functional Handbag",
        "override_mod_title": True,
        "version": "0.2.2",
        "links": [
            ("Patreon (공식)", "Functional Handbag 0.2.2 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/functional-mod-108516027"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] romantic complaints v1.0.1.package",
            "[utopya] romantic complaints",
            "utopya_romantic_complaints",
            "romantic complaints",
            "romantic_complaints",
            "romanticcomplaints",
        ],
        "name": "Romantic Complaints",
        "creator": "UTOPYA",
        "mod_title": "Romantic Complaints",
        "override_mod_title": True,
        "version": "1.0.1",
        "links": [
            ("Patreon (공식)", "Romantic Complaints v1.0.1 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/romantic-sims-4-128656481"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] first kiss mod a0.3.package",
            "[utopya] first kiss mod a0.1.package",
            "[utopya] first kiss mod",
            "[utopya] first kiss",
            "utopya_first_kiss",
            "first kiss mod",
            "first_kiss_mod",
            "firstkissmod",
            "[utopya] heightslidercompatibility",
            "heightslidercompatibility",
            "height slider compatibility",
        ],
        "name": "First Kiss Mod",
        "creator": "UTOPYA",
        "mod_title": "First Kiss Mod",
        "override_mod_title": True,
        "version": "a0.3",
        "requires_option_modal": True,
        "option_modal_prompt": "본체 모드는 필수 설치되며, 키 슬라이더 호환 스크립트([UTOPYA] HeightSliderCompatibility)는 원하는 경우 선택해 함께 다운로드할 수 있습니다.",
        "option_presets": [
            {
                "file_name": "[UTOPYA] First Kiss Mod a0.3.package",
                "label": "First Kiss Mod 본체 (a0.3 · 필수)",
                "description": "[UTOPYA] First Kiss Mod a0.3.package (퍼스트 키스 모드 본체)",
            },
        ],
        "optional_addons": [
            {
                "file_name": "[UTOPYA] HeightSliderCompatibility v2.ts4script",
                "label": "HeightSliderCompatibility (v2 · 키 슬라이더 호환 · 선택)",
                "member_prefixes": ["[utopya] heightslidercompatibility"],
            },
        ],
        "links": [
            ("Patreon (공식)", "First Kiss Mod a0.3 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/first-kiss-1-0-176476758"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] mistletoe kiss mod v0.1.package",
            "[utopya] mistletoe kiss mod",
            "[utopya] mistletoe kiss",
            "utopya_mistletoe_kiss",
            "mistletoe kiss mod",
            "mistletoe_kiss_mod",
            "mistletoekissmod",
            "mistletoe kiss",
            "mistletoe_kiss",
        ],
        "name": "Mistletoe Kiss Mod",
        "creator": "UTOPYA",
        "mod_title": "Mistletoe Kiss Mod",
        "override_mod_title": True,
        "version": "0.1",
        "links": [
            ("Patreon (공식)", "Mistletoe Kiss Mod v0.1 | UTOPYA", "https://www.patreon.com/posts/mistletoe-kiss-118908490"),
            ("Patreon (공식)", "Mistletoe Kiss Mod v0.1 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/mistletoe-kiss-118908490"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] together on a laptop 0.5.package",
            "[utopya] together on a laptop",
            "together on a laptop",
            "together_on_a_laptop",
            "[utopya] use laptop together",
            "utopya_use_laptop_together",
            "use laptop together",
            "use_laptop_together",
            "uselaptoptogether",
        ],
        "name": "Use Laptop Together",
        "creator": "UTOPYA",
        "mod_title": "Use Laptop Together",
        "override_mod_title": True,
        "version": "0.5",
        "links": [
            ("Patreon (공식)", "Use Laptop Together v0.5 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/use-laptop-0-5-117834485"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": ["volleyball mod", "volleyball_mod", "volleyballmod", "[utopya] volleyball", "utopya_volleyball", "volleyball"],
        "name": "Volleyball Mod",
        "creator": "UTOPYA",
        "mod_title": "Volleyball Mod",
        "override_mod_title": True,
        "version": "0.2.4",
        "links": [
            ("Patreon (공식)", "Volleyball Mod 0.2.4 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/volleyball-mod-0-166618081"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "twister game mod",
            "twister_game_mod",
            "twister mod",
            "twister_mod",
            "[utopya] twister",
            "utopya_twister",
            "twister box",
            "twister mat",
        ],
        "name": "Twister Game Mod",
        "creator": "UTOPYA",
        "mod_title": "Twister Game Mod",
        "override_mod_title": True,
        "version": "0.2.3",
        "requires_option_modal": True,
        "option_modal_prompt": "본체 모드는 필수 설치되며, 아래 세부 옵션 파일(Twister Mat, Twister Box)은 원하는 항목만 선택해 함께 다운로드할 수 있습니다.",
        "option_presets": [
            {
                "file_name": "[UTOPYA] Twister Mod 0.2.3.package",
                "label": "Twister Game Mod 본체 (v0.2.3 · 필수)",
                "description": "[UTOPYA] Twister Mod 0.2.3.package (트위스터 게임 모드 본체)",
            },
        ],
        "optional_addons": [
            {
                "file_name": "[UTOPYA] Twister Mat 0.2.1.package",
                "label": "Twister Mat (v0.2.1 · 선택)",
            },
            {
                "file_name": "[UTOPYA] Twister Box.package",
                "label": "Twister Box (선택)",
            },
        ],
        "links": [
            ("Patreon (공식)", "Twister Game Mod 0.2.3 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/twister-mod-158968693"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] vintage bicycle 0.2.package",
            "[utopya] vintage bicycle",
            "utopya_vintage_bicycle",
            "vintage bicycle 0.2",
            "vintage bicycle",
        ],
        "name": "[UTOPYA] Vintage Bicycle",
        "creator": "UTOPYA",
        "mod_title": "Vintage Bicycle (Ride Together)",
        "override_mod_title": True,
        "version": "0.2",
        "links": [
            ("Patreon (공식)", "Ride Together Update 0.5 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/ride-together-0-142863954"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] rental ebike station 0.2.package",
            "[utopya] rental ebike station",
            "utopya_rental_ebike_station",
            "rental ebike station 0.2",
            "rental ebike station",
        ],
        "name": "[UTOPYA] Rental Ebike Station",
        "creator": "UTOPYA",
        "mod_title": "Rental Ebike Station (Ride Together)",
        "override_mod_title": True,
        "version": "0.2",
        "links": [
            ("Patreon (공식)", "Ride Together Update 0.5 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/ride-together-0-142863954"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "[utopya] ride together_mod a0.5.package",
            "[utopya] ride together_mod",
            "ride together_mod",
            "ride_together_mod",
            "[utopya] ride together",
            "utopya_ride_together",
            "ride together",
            "ride_together",
        ],
        "name": "Ride Together",
        "creator": "UTOPYA",
        "mod_title": "Ride Together",
        "override_mod_title": True,
        "version": "a0.5",
        "links": [
            ("Patreon (공식)", "Ride Together Update 0.5 | UTOPYA", "https://www.patreon.com/UTOPYA_cc/posts/ride-together-0-142863954"),
            ("Patreon 채널", "UTOPYA Official Patreon", "https://www.patreon.com/UTOPYA_cc")
        ]
    },
    {
        "keywords": [
            "littlemssam_asktocookbakegrill.package",
            "littlemssam_asktocookbakegrill.ts4script",
            "littlemssam_asktocookbakegrill",
            "asktocookbakegrill",
            "ask_to_cook_bake_grill",
            "ask to cook/bake/grill/mix drink",
            "ask to cook bake grill mix drink",
            "ask-to-cook-bake-grill-mix-drink",
            "asktocookbake",
        ],
        "name": "Ask to Cook/Bake/Grill/Mix Drink!",
        "creator": "LittleMsSam",
        "mod_title": "Ask to Cook/Bake/Grill/Mix Drink!",
        "override_mod_title": True,
        "version": "2026.02.01",
        "links": [
            ("CurseForge (공식)", "Ask to Cook/Bake/Grill/Mix Drink! | LittleMsSam", "https://www.curseforge.com/sims4/mods/ask-to-cook-bake-grill-mix-drink-including")
        ]
    },
    {
        "keywords": [
            "littlemssam_heatupleftovers.package",
            "littlemssam_heatupleftovers",
            "heatupleftovers",
            "heat_up_leftovers",
            "heat up leftovers",
            "heat-up-leftovers",
        ],
        "name": "Heat Up Leftovers",
        "creator": "LittleMsSam",
        "mod_title": "Heat Up Leftovers",
        "override_mod_title": True,
        "version": "2026.12.02",
        "links": [
            ("CurseForge (공식)", "Heat Up Leftovers | LittleMsSam", "https://www.curseforge.com/sims4/mods/heat-up-leftovers")
        ]
    },
    {
        "keywords": [
            "littlemssam_rsm_bg_fooddrinksasclutter.package",
            "littlemssam_rsm_bg_fooddrinksasclutter",
            "fooddrinksasclutter",
            "food_drinks_as_clutter",
            "rsm - food & drinks as clutter",
            "food & drinks as clutter",
            "food and drinks as clutter",
            "rsm-food-drinks-as-clutter",
        ],
        "name": "RSM - Food & Drinks As Clutter",
        "creator": "LittleMsSam",
        "mod_title": "RSM - Food & Drinks As Clutter",
        "override_mod_title": True,
        "version": "2026.12.20",
        "links": [
            ("CurseForge (공식)", "RSM - Food & Drinks As Clutter | LittleMsSam", "https://www.curseforge.com/sims4/mods/rsm-food-drinks-as-clutter")
        ]
    },
    {
        "keywords": [
            "littlemssam_betterbutler.package",
            "littlemssam_betterbutler_cannotdie.package",
            "littlemssam_betterbutler_costfix.package",
            "littlemssam_betterbutler_gotosleep.package",
            "littlemssam_betterbutler_hiremorebutlers.package",
            "littlemssam_betterbutler_lockedstats_bladder.package",
            "littlemssam_betterbutler_lockedstats_energy.package",
            "littlemssam_betterbutler_lockedstats_fun.package",
            "littlemssam_betterbutler_lockedstats_hunger.package",
            "littlemssam_betterbutler_lockedstats_hygiene.package",
            "littlemssam_betterbutler_lockedstats_social.package",
            "littlemssam_betterbutler_noautocooking.package",
            "littlemssam_betterbutler_noautoputaway.package",
            "littlemssam_betterbutler_nogardening.package",
            "littlemssam_betterbutler",
            "better butler (and hire more butler)",
            "better-butler-and-hire-more-butler",
        ],
        "name": "Better Butler (and Hire more Butler)",
        "creator": "LittleMsSam",
        "mod_title": "Better Butler (and Hire more Butler)",
        "override_mod_title": True,
        "version": "2026.02.04",
        "links": [
            ("CurseForge (공식)", "Better Butler (and Hire more Butler) | LittleMsSam", "https://www.curseforge.com/sims4/mods/better-butler-and-hire-more-butler")
        ]
    },
    {
        "keywords": [
            "littlemssam_fooddelivery.package",
            "littlemssam_fooddelivery_addon_higherpricesbasedonhouseholdfunds.package",
            "littlemssam_fooddelivery",
            "food delivery service",
            "food-delivery-service",
        ],
        "name": "Food Delivery Service",
        "creator": "LittleMsSam",
        "mod_title": "Food Delivery Service",
        "override_mod_title": True,
        "version": "2026.05.08",
        "links": [
            ("CurseForge (공식)", "Food Delivery Service | LittleMsSam", "https://www.curseforge.com/sims4/mods/food-delivery-service")
        ]
    },
    {
        "keywords": [
            "littlemssam_rsm_bg_wakeupoverhaul.package",
            "littlemssam_rsm_bg_wakeupoverhaul",
            "wakeupoverhaul",
            "wake_up_overhaul",
            "rsm - wake up animation overhaul",
            "wake up animation overhaul",
            "rsm-wake-up-animation-overhaul",
        ],
        "name": "Wake Up Animation Overhaul",
        "creator": "LittleMsSam",
        "mod_title": "Wake Up Animation Overhaul",
        "override_mod_title": True,
        "version": "2025.07.08",
        "links": [
            ("CurseForge (공식)", "RSM - Wake Up Animation Overhaul | LittleMsSam", "https://www.curseforge.com/sims4/mods/rsm-wake-up-animation-overhaul")
        ]
    },
    {
        "keywords": [
            "littlemssam_betternanny.package",
            "littlemssam_betternanny_age_adult-elder.package",
            "littlemssam_betternanny_behaviourdoesnotaffecthousehold.package",
            "littlemssam_betternanny_nocooking.package",
            "littlemssam_betternanny_nocooking.ts4script",
            "littlemssam_betternanny_regular_and_secondnanny_mainmod.package",
            "littlemssam_betternanny_regular_and_secondnanny_workingtime_8am-8pm_plusweekend.package",
            "littlemssam_betternanny",
            "better nanny (second nanny & more)",
            "better-nanny-second-nanny-more",
        ],
        "name": "Better Nanny (Second Nanny & more)",
        "creator": "LittleMsSam",
        "mod_title": "Better Nanny (Second Nanny & more)",
        "override_mod_title": True,
        "version": "2026.12.02",
        "links": [
            ("CurseForge (공식)", "Better Nanny (Second Nanny & more) | LittleMsSam", "https://www.curseforge.com/sims4/mods/better-nanny-second-nanny-more")
        ]
    },
    {
        "keywords": [
            "littlemssam_letfriendsageup.ts4script",
            "littlemssam_letfriendsageup.package",
            "littlemssam_letfriendsageup",
            "letfriendsageup",
            "let_friends_age_up",
            "let friends age up",
            "let-friends-age-up",
        ],
        "name": "Let Friends Age Up",
        "creator": "LittleMsSam",
        "mod_title": "Let Friends Age Up",
        "override_mod_title": True,
        "version": "2026.11.07",
        "links": [
            ("CurseForge (공식)", "Let Friends Age Up | LittleMsSam", "https://www.curseforge.com/sims4/mods/let-friends-age-up")
        ]
    },
    {
        "keywords": [
            "littlemssam_rsm_bg_autobushteethafterpuking.ts4script",
            "littlemssam_rsm_bg_autobrushteethafterpuking.ts4script",
            "littlemssam_rsm_bg_autobrushteethafterpuking.package",
            "littlemssam_rsm_bg_autobrushteethafterpuking_addon_aftereatingtoo.package",
            "littlemssam_rsm_bg_autobrushteethafterpuking",
            "autobrushteethafterpuking",
            "auto_brush_teeth_after_puking",
            "rsm - auto brush teeth after puking",
            "auto brush teeth after puking",
            "rsm-auto-brush-teeth",
        ],
        "name": "RSM - Auto Brush Teeth after Puking",
        "creator": "LittleMsSam",
        "mod_title": "RSM - Auto Brush Teeth after Puking",
        "override_mod_title": True,
        "version": "2026.08.09",
        "links": [
            ("CurseForge (공식)", "RSM - Auto Brush Teeth after Puking | LittleMsSam", "https://www.curseforge.com/sims4/mods/rsm-auto-brush-teeth")
        ]
    },
    {
        "keywords": [
            "frequentlybasic_flavoredmemories.package",
            "frequentlybasic_flavoredmemories",
            "flavoredmemories",
            "flavored_memories",
            "flavored memories",
            "flavored-memories",
        ],
        "name": "Flavored Memories",
        "creator": "FrequentlyBasic",
        "mod_title": "Flavored Memories",
        "override_mod_title": True,
        "version": "2026.12.03",
        "links": [
            ("CurseForge (공식)", "Flavored Memories | FrequentlyBasic", "https://www.curseforge.com/sims4/mods/flavored-memories")
        ]
    },
    {
        "keywords": [
            "frequentlybasic_captainwhitaker_thejoyfulghostdog.package",
            "frequentlybasic_captainwhitaker_thejoyfulghostdog",
            "captainwhitaker_thejoyfulghostdog",
            "thejoyfulghostdog",
            "the_joyful_ghost_dog",
            "captain whitaker - the joyful ghost dog",
            "captain whitaker the joyful ghost dog",
            "captain-whitaker-the-joyful-ghost-dog",
        ],
        "name": "Captain Whitaker - The Joyful Ghost Dog",
        "creator": "FrequentlyBasic",
        "mod_title": "Captain Whitaker - The Joyful Ghost Dog",
        "override_mod_title": True,
        "version": "2025.07.27",
        "links": [
            ("CurseForge (공식)", "Captain Whitaker - The Joyful Ghost Dog | FrequentlyBasic", "https://www.curseforge.com/sims4/mods/captain-whitaker-the-joyful-ghost-dog")
        ]
    },
    {
        "keywords": [
            "frequentlybasic_captainwhitaker_thegoodluckpup.package",
            "frequentlybasic_captainwhitaker_thegoodluckpup",
            "captainwhitaker_thegoodluckpup",
            "thegoodluckpup",
            "the_good_luck_pup",
            "captain whitaker - the good luck pup",
            "captain whitaker the good luck pup",
            "captain-whitaker-the-good-luck-pup",
        ],
        "name": "Captain Whitaker - The Good Luck Pup",
        "creator": "FrequentlyBasic",
        "mod_title": "Captain Whitaker - The Good Luck Pup",
        "override_mod_title": True,
        "version": "2026.05.14",
        "links": [
            ("CurseForge (공식)", "Captain Whitaker - The Good Luck Pup | FrequentlyBasic", "https://www.curseforge.com/sims4/mods/captain-whitaker-the-good-luck-pup")
        ]
    },
    {
        "keywords": [
            "frequentlybasic_captainwhitaker_theailmentdogtor.package",
            "frequentlybasic_captainwhitaker_theailmentdogtor",
            "captainwhitaker_theailmentdogtor",
            "theailmentdogtor",
            "the_ailment_dogtor",
            "captain whitaker - the ailment dogtor",
            "captain whitaker the ailment dogtor",
            "captain-whitaker-the-ailment-dogtor",
        ],
        "name": "Captain Whitaker - The Ailment Dogtor",
        "creator": "FrequentlyBasic",
        "mod_title": "Captain Whitaker - The Ailment Dogtor",
        "override_mod_title": True,
        "version": "2025.07.27",
        "links": [
            ("CurseForge (공식)", "Captain Whitaker - The Ailment Dogtor | FrequentlyBasic", "https://www.curseforge.com/sims4/mods/captain-whitaker-the-ailment-dogtor")
        ]
    },
    {
        "keywords": [
            "frequentlybasic_captainwhitaker_theghostdogscurse.package",
            "frequentlybasic_captainwhitaker_theghostdogscurse",
            "captainwhitaker_theghostdogscurse",
            "theghostdogscurse",
            "the_ghost_dogs_curse",
            "captain whitaker - the ghost dog's curse",
            "captain whitaker - the ghost dogs curse",
            "captain whitaker the ghost dog's curse",
            "captain whitaker the ghost dogs curse",
            "captain-whitaker-the-ghost-dogs-curse",
        ],
        "name": "Captain Whitaker - The Ghost Dog's Curse",
        "creator": "FrequentlyBasic",
        "mod_title": "Captain Whitaker - The Ghost Dog's Curse",
        "override_mod_title": True,
        "version": "2026.05.14",
        "links": [
            ("CurseForge (공식)", "Captain Whitaker - The Ghost Dog's Curse | FrequentlyBasic", "https://www.curseforge.com/sims4/mods/captain-whitaker-the-ghost-dogs-curse")
        ]
    },
    {
        "keywords": [
            "frequentlybasic_captainwhitakerfix.package",
            "frequentlybasic_captainwhitakerfix.ts4script",
            "frequentlybasic_captainwhitakerfix",
            "captainwhitakerfix",
            "captain_whitaker_fix",
            "captain whitaker fix",
            "captain-whitaker-fix",
        ],
        "name": "Captain Whitaker Fix",
        "creator": "FrequentlyBasic",
        "mod_title": "Captain Whitaker Fix",
        "override_mod_title": True,
        "version": "2026.05.14",
        "links": [
            ("CurseForge (공식)", "Captain Whitaker Fix | FrequentlyBasic", "https://www.curseforge.com/sims4/mods/captain-whitaker-fix")
        ]
    },
    {
        "keywords": [
            "mercuryfoam_trma_tags.ts4script",
            "mercuryfoam_trma",
            "trma_martialarts",
            "martialartsgi",
            "vo_mfspar_",
            "martial arts mod",
            "martial_arts_mod",
            "tankyfix",
        ],
        "name": "Martial Arts Mod",
        "creator": "Tanky",
        "mod_title": "Martial Arts Mod",
        "override_mod_title": True,
        "version": "2.1",
        "links": [
            ("Patreon (공식)", "Martial Arts Mod | Tanky", "https://www.patreon.com/TankyFix/posts/martial-arts-mod-124737889"),
            ("Patreon 채널", "Tanky Official Patreon", "https://www.patreon.com/TankyFix")
        ]
    },
    {
        "keywords": [
            "ilkavelle_lettertofatherwinter.package",
            "ilkavelle_lettertofatherwinter.zip",
            "ilkavelle_lettertofatherwinter",
            "lettertofatherwinter",
            "letter_to_father_winter",
            "letter to father winter",
            "letter-to-father-winter",
        ],
        "name": "Letter to Father Winter",
        "creator": "IlkaVelle",
        "mod_title": "Letter to Father Winter",
        "override_mod_title": True,
        "version": "2025.01.23",
        "links": [
            ("Patreon (공식)", "Letter to Father Winter | IlkaVelle", "https://www.patreon.com/ilkavelle/posts/letter-to-father-118562777"),
            ("Patreon 채널", "IlkaVelle Official Patreon", "https://www.patreon.com/ilkavelle")
        ]
    },
    {
        "keywords": [
            "simkatu_extended_phone_calls.package",
            "simkatu_extended_phone_calls",
            "extended_phone_calls",
            "extended phone calls",
        ],
        "name": "Extended Phone Calls",
        "creator": "simkatu",
        "mod_title": "Extended Phone Calls",
        "override_mod_title": True,
        "version": "2026.07.03",
        "links": [
            ("Patreon (공식)", "extended phone calls | simkatu", "https://www.patreon.com/simkatu/posts/extended-phone-117285790"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_reading_override_v3.package",
            "simkatu_reading_override.package",
            "simkatu_reading_override",
            "reading_override",
            "reading override",
            "reading-override",
            "simkatu_animations_addon_loungechair.package",
            "simkatu_animations_addon_loungechair",
            "simkatu_animations_addon_murphybed_sp16.package",
            "simkatu_animations_addon_murphybed_sp16",
        ],
        "name": "Reading Override",
        "creator": "simkatu",
        "mod_title": "Reading Override",
        "override_mod_title": True,
        "version": "3",
        "links": [
            ("Patreon (공식)", "reading override (v3) | simkatu", "https://www.patreon.com/simkatu/posts/reading-override-174169741"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_eating_at_the_table_animation_override.package",
            "simkatu_eating_at_the_table.package",
            "simkatu_eating_at_table.package",
            "simkatu_eating_at_the_table",
            "simkatu_eating_at_table",
            "eating_at_the_table_animation_override",
            "eating at the table animation override",
            "eating-at-table",
        ],
        "name": "Eating at the Table Animation Override",
        "creator": "simkatu",
        "mod_title": "Eating at the Table Animation Override",
        "override_mod_title": True,
        "version": "2025.07.26",
        "links": [
            ("Patreon (공식)", "eating at the table animation override | simkatu", "https://www.patreon.com/simkatu/posts/eating-at-table-134998014"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_functional_mini_easels.package",
            "simkatu_functional_mini_easels",
            "functional_mini_easels",
            "functional mini easels",
        ],
        "name": "Painting Animation Override - Functional Mini Easels",
        "creator": "simkatu",
        "mod_title": "Painting Animation Override - Functional Mini Easels",
        "override_mod_title": True,
        "version": "2026.08.02",
        "links": [
            ("Patreon (공식)", "painting animation override (Functional Mini Easels) | simkatu", "https://www.patreon.com/simkatu/posts/painting-mini-130600688"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_canvas_frame_override_v1.package",
            "simkatu_canvas_frame_override_v2.package",
            "simkatu_canvas_frame_override_v3.package",
            "simkatu_canvas_frame_override_v1",
            "simkatu_canvas_frame_override_v2",
            "simkatu_canvas_frame_override_v3",
            "simkatu_canvas_frame_override",
            "canvas_frame_override",
            "canvas frame override",
        ],
        "name": "Painting Animation Override - Canvas Frame Override",
        "creator": "simkatu",
        "mod_title": "Painting Animation Override - Canvas Frame Override",
        "override_mod_title": True,
        "version": "2026.08.02",
        "links": [
            ("Patreon (공식)", "painting animation override (Canvas Frame Override) | simkatu", "https://www.patreon.com/simkatu/posts/painting-mini-130600688"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_painting_animation_override.package",
            "simkatu_painting_animation_override_gender_neutral.package",
            "simkatu_painting_override.package",
            "simkatu_painting_animation_override_gender_neutral",
            "simkatu_painting_animation_override",
            "simkatu_painting_override",
            "simkatu_painting",
            "painting_animation_override",
            "painting animation override",
            "painting-animation-override",
        ],
        "name": "Painting Animation Override",
        "creator": "simkatu",
        "mod_title": "Painting Animation Override",
        "override_mod_title": True,
        "version": "2026.08.02",
        "links": [
            ("Patreon (공식)", "painting animation override | simkatu", "https://www.patreon.com/simkatu/posts/painting-mini-130600688"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_compute_animation_override.package",
            "simkatu_computer_animation_override.package",
            "simkatu_compute_animation_override",
            "simkatu_computer_animation_override",
            "compute_animation_override",
            "computer_animation_override",
            "computer animation override",
            "computer-animation-override",
        ],
        "name": "Computer Animation Override",
        "creator": "simkatu",
        "mod_title": "Computer Animation Override",
        "override_mod_title": True,
        "version": "2025.06.25",
        "links": [
            ("Patreon (공식)", "computer animation override | simkatu", "https://www.patreon.com/simkatu/posts/computer-126595678"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_phone_calls_animations_override.package",
            "simkatu_phone_call_animation_override.package",
            "simkatu_phone_calls_animations_override",
            "simkatu_phone_call_animation_override",
            "phone_calls_animations_override",
            "phone_call_animation_override",
            "phone call animations override",
            "phone call animation override",
            "phone-call-animations-override",
        ],
        "name": "Phone Call Animation Override",
        "creator": "simkatu",
        "mod_title": "Phone Call Animation Override",
        "override_mod_title": True,
        "version": "2025.06.04",
        "links": [
            ("Patreon (공식)", "phone call animations override | simkatu", "https://www.patreon.com/simkatu/posts/phone-call-118902550"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_writing_animation_override.package",
            "simkatu_writing_animation_override",
            "writing_animation_override",
            "writing animation override",
            "writing-animation-override",
            "writing-override",
        ],
        "name": "Writing Animation Override",
        "creator": "simkatu",
        "mod_title": "Writing Animation Override",
        "override_mod_title": True,
        "version": "2024.10.16",
        "links": [
            ("Patreon (공식)", "writing animation override | simkatu", "https://www.patreon.com/simkatu/posts/writing-override-113770138"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_relaxed_tv_watching_override.package",
            "simkatu_relaxed_tv_watching_override",
            "simkatu_relaxed_tv_watching_animation_override",
            "relaxed_tv_watching_override",
            "relaxed tv watching animations override",
            "relaxed tv watching animation override",
            "relaxed tv watching override",
            "relaxed-tv-watching",
        ],
        "name": "Relaxed TV Watching Animation Override",
        "creator": "simkatu",
        "mod_title": "Relaxed TV Watching Animation Override",
        "override_mod_title": True,
        "version": "2026.10.30",
        "links": [
            ("Patreon (공식)", "relaxed tv watching animations override | simkatu", "https://www.patreon.com/simkatu/posts/relaxed-tv-113487807"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_singing_animation_with_microphone.package",
            "simkatu_singing_animation_with_microphone",
            "simkatu_override_of_singing_animation_with_microphone.package",
            "simkatu_override_of_singing_animation_with_microphone",
            "simkatu_singing_with_microphone.package",
            "simkatu_singing_with_microphone",
            "simkatu_singing_override.package",
            "simkatu_singing_override",
            "override_of_singing_animation_with_microphone",
            "override of singing animation with microphone",
            "singing_animation_with_microphone",
            "singing animation with microphone",
            "singing_with_microphone_override",
            "override-of-with-107265096",
        ],
        "name": "Override of Singing Animation with Microphone",
        "creator": "simkatu",
        "mod_title": "Override of Singing Animation with Microphone",
        "override_mod_title": True,
        "version": "2024.07.01",
        "links": [
            ("Patreon (공식)", "override of singing animation with microphone | simkatu", "https://www.patreon.com/simkatu/posts/override-of-with-107265096"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_tryonweddingpromoutfits_wardrobeplatform_addon.package",
            "simkatu_tryonweddingpromoutfits_wardrobeplatform_addon",
            "tryonweddingpromoutfits_wardrobeplatform_addon",
            "wardrobeplatform_addon",
            "wardrobe platform addon",
            "try on wedding & prom outfits - addon",
            "try on wedding and prom outfits - addon",
        ],
        "name": "Try on Wedding & Prom Outfits - Addon",
        "creator": "simkatu",
        "mod_title": "Try on Wedding & Prom Outfits - Addon",
        "override_mod_title": True,
        "version": "2026.10.26",
        "links": [
            ("Patreon (공식)", "try on wedding & prom outfits | simkatu", "https://www.patreon.com/simkatu/posts/try-on-wedding-166429206"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_tryonweddingpromoutfits_alllots_v1.package",
            "simkatu_tryonweddingpromoutfits_retailthriftlots_v2.package",
            "simkatu_tryonweddingpromoutfits",
            "tryonweddingpromoutfits",
            "try on wedding & prom outfits",
            "try on wedding and prom outfits",
            "try-on-wedding-166429206",
        ],
        "name": "Try on Wedding & Prom Outfits",
        "creator": "simkatu",
        "mod_title": "Try on Wedding & Prom Outfits",
        "override_mod_title": True,
        "version": "2026.10.26",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 부지 적용 버전을 선택해 주세요. (allLots_v1 / retailThriftLots_v2 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_tryOnWeddingPromOutfits_allLots_v1.package",
                "label": "allLots_v1 (모든 부지 적용)",
                "match_tokens": ["alllots_v1"],
            },
            {
                "file_name": "simkatu_tryOnWeddingPromOutfits_retailThriftLots_v2.package",
                "label": "retailThriftLots_v2 (상점 · 중고매장 부지 전용)",
                "match_tokens": ["retailthriftlots_v2"],
            },
        ],
        "links": [
            ("Patreon (공식)", "try on wedding & prom outfits | simkatu", "https://www.patreon.com/simkatu/posts/try-on-wedding-166429206"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_selfcare_washface.package",
            "simkatu_selfcare_washface",
            "selfcare_washface",
            "washface",
            "selfcare - wash face",
        ],
        "name": "Selfcare - Wash Face",
        "creator": "simkatu",
        "mod_title": "Selfcare - Wash Face",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "wash face and sanitize hands | simkatu", "https://www.patreon.com/simkatu/posts/wash-face-and-159477437"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_selfcare_handsanitizer.package",
            "simkatu_selfcare_handsanitizer",
            "selfcare_handsanitizer",
            "handsanitizer",
            "selfcare - hand sanitizer",
        ],
        "name": "Selfcare - Hand Sanitizer",
        "creator": "simkatu",
        "mod_title": "Selfcare - Hand Sanitizer",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "wash face and sanitize hands | simkatu", "https://www.patreon.com/simkatu/posts/wash-face-and-159477437"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_selfcare_addon_purchasefromcomputer.package",
            "simkatu_selfcare_addon_purchasefromcomputer",
            "selfcare_addon_purchasefromcomputer",
            "purchasefromcomputer",
            "purchase from computer",
            "selfcare - addon - purchase from computer",
        ],
        "name": "Selfcare - Addon - Purchase From Computer",
        "creator": "simkatu",
        "mod_title": "Selfcare - Addon - Purchase From Computer",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "wash face and sanitize hands | simkatu", "https://www.patreon.com/simkatu/posts/wash-face-and-159477437"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_selfcare_wallsanitizer_gettowork_override.package",
            "simkatu_selfcare_wallsanitizer_gettowork_override",
            "simkatu_selfcare_wallsanitizer_gettowork",
            "wallsanitizer_gettowork",
            "selfcare - wall sanitizer - get to work",
        ],
        "name": "Selfcare - Wall Sanitizer - Get To Work",
        "creator": "simkatu",
        "mod_title": "Selfcare - Wall Sanitizer - Get To Work",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "wash face and sanitize hands | simkatu", "https://www.patreon.com/simkatu/posts/wash-face-and-159477437"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_selfcare_wallsanitizer_basegame.package",
            "simkatu_selfcare_wallsanitizer_basegame",
            "wallsanitizer_basegame",
            "simkatu_selfcare_wallsanitizer",
            "wallsanitizer",
            "selfcare - wall sanitizer - base game",
        ],
        "name": "Selfcare - Wall Sanitizer - Base Game",
        "creator": "simkatu",
        "mod_title": "Selfcare - Wall Sanitizer - Base Game",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "wash face and sanitize hands | simkatu", "https://www.patreon.com/simkatu/posts/wash-face-and-159477437"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_mirrorphoto_posepack_female.package",
            "simkatu_mirrorphoto_posepack_female",
            "mirrorphoto_posepack_female",
            "posepack_female",
            "mirror photo posepack female",
            "mirror selfie - mirror photo posepack female",
        ],
        "name": "Mirror Selfie - Mirror Photo Posepack Female",
        "creator": "simkatu",
        "mod_title": "Mirror Selfie - Mirror Photo Posepack Female",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "mirror selfie | simkatu", "https://www.patreon.com/simkatu/posts/mirror-selfie-146833653"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_mirrorphoto_posepack_male.package",
            "simkatu_mirrorphoto_posepack_male",
            "mirrorphoto_posepack_male",
            "posepack_male",
            "mirror photo posepack male",
            "mirror selfie - mirror photo posepack male",
        ],
        "name": "Mirror Selfie - Mirror Photo Posepack Male",
        "creator": "simkatu",
        "mod_title": "Mirror Selfie - Mirror Photo Posepack Male",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "mirror selfie | simkatu", "https://www.patreon.com/simkatu/posts/mirror-selfie-146833653"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_mirrorphoto_phone.package",
            "simkatu_mirrorphoto_phone",
            "mirrorphoto_phone",
            "mirror photo phone",
            "mirror selfie - mirror photo phone",
        ],
        "name": "Mirror Selfie - Mirror Photo Phone",
        "creator": "simkatu",
        "mod_title": "Mirror Selfie - Mirror Photo Phone",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "mirror selfie | simkatu", "https://www.patreon.com/simkatu/posts/mirror-selfie-146833653"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_mirrorphoto_v2_genderneutral.package",
            "simkatu_mirrorphoto_v2_genderneutral",
            "mirrorphoto_v2_genderneutral",
            "mirror selfie - mirror photo v2",
            "mirror photo v2",
        ],
        "name": "Mirror Selfie - Mirror Photo v2",
        "creator": "simkatu",
        "mod_title": "Mirror Selfie - Mirror Photo v2",
        "override_mod_title": True,
        "version": "2026.08.31",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Mirror Photo 버전을 선택해 주세요. (mirrorphoto 기본 / v2 genderneutral 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_mirrorphoto.package",
                "label": "mirrorphoto (기본 버전 · 택1)",
                "match_tokens": ["simkatu_mirrorphoto.package"],
            },
            {
                "file_name": "simkatu_mirrorphoto_v2_genderneutral.package",
                "label": "mirrorphoto_v2_genderneutral (성별 무관 v2 · 택1)",
                "match_tokens": ["mirrorphoto_v2_genderneutral"],
            },
        ],
        "links": [
            ("Patreon (공식)", "mirror selfie | simkatu", "https://www.patreon.com/simkatu/posts/mirror-selfie-146833653"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_mirrorphoto.package",
            "simkatu_mirrorphoto",
            "mirrorphoto",
            "mirror selfie - mirror photo",
            "mirror-selfie-146833653",
        ],
        "name": "Mirror Selfie - Mirror Photo",
        "creator": "simkatu",
        "mod_title": "Mirror Selfie - Mirror Photo",
        "override_mod_title": True,
        "version": "2026.08.31",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Mirror Photo 버전을 선택해 주세요. (mirrorphoto 기본 / v2 genderneutral 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_mirrorphoto.package",
                "label": "mirrorphoto (기본 버전 · 택1)",
                "match_tokens": ["simkatu_mirrorphoto.package"],
            },
            {
                "file_name": "simkatu_mirrorphoto_v2_genderneutral.package",
                "label": "mirrorphoto_v2_genderneutral (성별 무관 v2 · 택1)",
                "match_tokens": ["mirrorphoto_v2_genderneutral"],
            },
        ],
        "links": [
            ("Patreon (공식)", "mirror selfie | simkatu", "https://www.patreon.com/simkatu/posts/mirror-selfie-146833653"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_read_in_bed.package",
            "simkatu_read_in_bed",
            "simkatu_readinbed.package",
            "simkatu_readinbed",
            "read_in_bed",
            "read in bed",
            "readinbed",
            "read-in-bed-128394840",
        ],
        "name": "Read in Bed",
        "creator": "simkatu",
        "mod_title": "Read in Bed",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "read in bed | simkatu", "https://www.patreon.com/simkatu/posts/read-in-bed-128394840"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_music_listening_interactions_autonomy_off.package",
            "simkatu_music_listening_interactions_autonomy_off",
            "music_listening_interactions_autonomy_off",
            "simkatu_music_listening_interactions.package",
            "simkatu_music_listening_interactions",
            "music_listening_interactions",
            "new music listening interactions",
            "music listening interactions",
            "new-music-114984579",
        ],
        "name": "Music Listening Interactions",
        "creator": "simkatu",
        "mod_title": "Music Listening Interactions",
        "override_mod_title": True,
        "version": "2026.03.20",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Music Listening Interactions 버전을 선택해 주세요. (기본 버전 / Autonomy Off 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_music_listening_interactions.package",
                "label": "music_listening_interactions (기본 버전 · 택1)",
                "match_tokens": ["simkatu_music_listening_interactions.package"],
            },
            {
                "file_name": "simkatu_music_listening_interactions_autonomy_off.package",
                "label": "music_listening_interactions_autonomy_off (자율성 끄기 · 택1)",
                "match_tokens": ["music_listening_interactions_autonomy_off"],
            },
        ],
        "links": [
            ("Patreon (공식)", "new music listening interactions | simkatu", "https://www.patreon.com/simkatu/posts/new-music-114984579"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_cry_mod_v2.package",
            "simkatu_cry_mod_v2",
            "simkatu_cry_mod.package",
            "simkatu_cry_mod",
            "cry_mod_v2",
            "cry_mod",
            "cry mod",
            "cry-mod-v-2-141863817",
        ],
        "name": "Cry Mod",
        "creator": "simkatu",
        "mod_title": "Cry Mod",
        "override_mod_title": True,
        "version": "2",
        "links": [
            ("Patreon (공식)", "cry mod v.2 | simkatu", "https://www.patreon.com/simkatu/posts/cry-mod-v-2-141863817"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_nap_on_the_table_more_energy.package",
            "simkatu_nap_on_the_table_more_energy",
            "nap_on_the_table_more_energy",
            "simkatu_nap_on_the_table.package",
            "simkatu_nap_on_the_table",
            "nap_on_the_table",
            "nap on the table",
            "nap-on-table-112677899",
        ],
        "name": "Nap on the Table",
        "creator": "simkatu",
        "mod_title": "Nap on the Table",
        "override_mod_title": True,
        "version": "2026.05.15",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Nap on the Table 버전을 선택해 주세요. (기본 버전 / More Energy 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_nap_on_the_table.package",
                "label": "nap_on_the_table (기본 버전 · 택1)",
                "match_tokens": ["simkatu_nap_on_the_table.package"],
            },
            {
                "file_name": "simkatu_nap_on_the_table_more_energy.package",
                "label": "nap_on_the_table_more_energy (에너지 회복 증가 · 택1)",
                "match_tokens": ["nap_on_the_table_more_energy"],
            },
        ],
        "links": [
            ("Patreon (공식)", "nap on the table | simkatu", "https://www.patreon.com/simkatu/posts/nap-on-table-112677899"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_mod_endless_grief_with_autonomy.package",
            "simkatu_mod_endless_grief_with_autonomy",
            "simkatu_mod_endless_grief_without_autonomy.package",
            "simkatu_mod_endless_grief_without_autonomy",
            "endless_grief_with_autonomy",
            "endless_grief_without_autonomy",
            "simkatu_mod_endless_grief",
            "endless_grief",
            "endless grief",
            "endless-grief-111074342",
        ],
        "name": "Endless Grief",
        "creator": "simkatu",
        "mod_title": "Endless Grief",
        "override_mod_title": True,
        "version": "2026.03.20",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Endless Grief 버전을 선택해 주세요. (With Autonomy / Without Autonomy 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_mod_endless_grief_with_autonomy.package",
                "label": "endless_grief_with_autonomy (자율성 켜기 · 택1)",
                "match_tokens": ["endless_grief_with_autonomy"],
            },
            {
                "file_name": "simkatu_mod_endless_grief_without_autonomy.package",
                "label": "endless_grief_without_autonomy (자율성 끄기 · 택1)",
                "match_tokens": ["endless_grief_without_autonomy"],
            },
        ],
        "links": [
            ("Patreon (공식)", "endless grief | simkatu", "https://www.patreon.com/simkatu/posts/endless-grief-111074342"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_group_announcements.package",
            "simkatu_group_announcements",
            "group_announcements",
            "group announcements",
            "group-165200366",
        ],
        "name": "Group Announcements",
        "creator": "simkatu",
        "mod_title": "Group Announcements",
        "override_mod_title": True,
        "version": "2026.12.05",
        "links": [
            ("Patreon (공식)", "group announcements | simkatu", "https://www.patreon.com/simkatu/posts/group-165200366"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_cuddle_while_watching_tv.package",
            "simkatu_cuddle_while_watching_tv",
            "cuddle_while_watching_tv",
            "cuddle while watching tv",
            "cuddle-while-tv-161199341",
        ],
        "name": "Cuddle While Watching TV",
        "creator": "simkatu",
        "mod_title": "Cuddle While Watching TV",
        "override_mod_title": True,
        "version": "2026.08.31",
        "links": [
            ("Patreon (공식)", "cuddle while watching tv | simkatu", "https://www.patreon.com/simkatu/posts/cuddle-while-tv-161199341"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_intimate_lap_kiss.package",
            "simkatu_intimate_lap_kiss",
            "intimate_lap_kiss",
            "intimate lap kiss",
            "intimate-lap-156435424",
        ],
        "name": "Intimate Lap Kiss",
        "creator": "simkatu",
        "mod_title": "Intimate Lap Kiss",
        "override_mod_title": True,
        "version": "2026.04.24",
        "links": [
            ("Patreon (공식)", "intimate lap kiss | simkatu", "https://www.patreon.com/simkatu/posts/intimate-lap-156435424"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_hangout_and_chat_on_bed.package",
            "simkatu_hangout_and_chat_on_bed",
            "hangout_and_chat_on_bed",
            "hang_out_and_chat_on_the_bed",
            "hang out and chat on the bed",
            "hangout and chat on bed",
            "hang-out-and-on-143636880",
        ],
        "name": "Hang Out and Chat on the Bed",
        "creator": "simkatu",
        "mod_title": "Hang Out and Chat on the Bed",
        "override_mod_title": True,
        "version": "2026.07.03",
        "links": [
            ("Patreon (공식)", "hang out and chat on the bed | simkatu", "https://www.patreon.com/simkatu/posts/hang-out-and-on-143636880"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_interaction_ask_to_learn_how_to_kiss.package",
            "simkatu_interaction_ask_to_learn_how_to_kiss",
            "interaction_ask_to_learn_how_to_kiss",
            "ask_to_learn_how_to_kiss",
            "ask to learn how to kiss",
            "new-interaction-109317608",
        ],
        "name": "Ask to Learn How to Kiss",
        "creator": "simkatu",
        "mod_title": "Ask to Learn How to Kiss",
        "override_mod_title": True,
        "version": "2025.04.07",
        "links": [
            ("Patreon (공식)", "new interaction \"ask to learn how to kiss\" | simkatu", "https://www.patreon.com/simkatu/posts/new-interaction-109317608"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_show_off_the_baby.package",
            "simkatu_show_off_the_baby",
            "show_off_the_baby",
            "show off the baby",
            "show-off-baby-145686121",
        ],
        "name": "Show Off the Baby",
        "creator": "simkatu",
        "mod_title": "Show Off the Baby",
        "override_mod_title": True,
        "version": "2025.12.12",
        "links": [
            ("Patreon (공식)", "show off the baby | simkatu", "https://www.patreon.com/simkatu/posts/show-off-baby-145686121"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_dance_with_baby_in_arms.package",
            "simkatu_dance_with_baby_in_arms",
            "dance_with_baby_in_arms",
            "dance with baby in arms",
            "dance-with-baby-132101139",
        ],
        "name": "Dance with Baby in Arms",
        "creator": "simkatu",
        "mod_title": "Dance with Baby in Arms",
        "override_mod_title": True,
        "version": "2025.06.23",
        "links": [
            ("Patreon (공식)", "dance with baby in arms | simkatu", "https://www.patreon.com/simkatu/posts/dance-with-baby-132101139"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_nap_with_baby_in_bed_v2_more_energy.package",
            "simkatu_nap_with_baby_in_bed_v2_more_energy",
            "nap_with_baby_in_bed_v2_more_energy",
            "simkatu_nap_with_baby_in_bed.package",
            "simkatu_nap_with_baby_in_bed",
            "nap_with_baby_in_bed",
            "nap with baby in bed",
            "nap-with-baby-in-137123858",
        ],
        "name": "Nap With Baby in Bed",
        "creator": "simkatu",
        "mod_title": "Nap With Baby in Bed",
        "override_mod_title": True,
        "version": "2026.04.18",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Nap With Baby in Bed 버전을 선택해 주세요. (기본 버전 / v2 More Energy 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_nap_with_baby_in_bed.package",
                "label": "nap_with_baby_in_bed (기본 버전 · 택1)",
                "match_tokens": ["simkatu_nap_with_baby_in_bed.package"],
            },
            {
                "file_name": "simkatu_nap_with_baby_in_bed_v2_more_energy.package",
                "label": "nap_with_baby_in_bed_v2_more_energy (에너지 회복 증가 v2 · 택1)",
                "match_tokens": ["nap_with_baby_in_bed_v2_more_energy"],
            },
        ],
        "links": [
            ("Patreon (공식)", "nap with baby in bed | simkatu", "https://www.patreon.com/simkatu/posts/nap-with-baby-in-137123858"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_nap_with_infant.package",
            "simkatu_nap_with_infant",
            "nap_with_infant",
            "take a nap with infant",
            "take a nap with a infant",
            "take a nap with an infant",
            "take-nap-with-116027318",
        ],
        "name": "Take a Nap with Infant",
        "creator": "simkatu",
        "mod_title": "Take a Nap with Infant",
        "override_mod_title": True,
        "version": "2025.02.25",
        "links": [
            ("Patreon (공식)", "take a nap with infant | simkatu", "https://www.patreon.com/simkatu/posts/take-nap-with-116027318"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_nap_with_toddler.package",
            "simkatu_nap_with_toddler",
            "nap_with_toddler",
            "take a nap with a toddler",
            "take a nap with toddler",
            "take-nap-with-172527464",
        ],
        "name": "Take a Nap with a Toddler",
        "creator": "simkatu",
        "mod_title": "Take a Nap with a Toddler",
        "override_mod_title": True,
        "version": "2026.10.17",
        "links": [
            ("Patreon (공식)", "take a nap with a toddler | simkatu", "https://www.patreon.com/simkatu/posts/take-nap-with-172527464"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_nap_with_child.package",
            "simkatu_nap_with_child",
            "nap_with_child",
            "take a nap with a child",
            "take a nap with child",
            "take-nap-with-171262356",
        ],
        "name": "Take a Nap with a Child",
        "creator": "simkatu",
        "mod_title": "Take a Nap with a Child",
        "override_mod_title": True,
        "version": "2026.10.02",
        "links": [
            ("Patreon (공식)", "take a nap with a child | simkatu", "https://www.patreon.com/simkatu/posts/take-nap-with-171262356"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_infant_lap_interactions.package",
            "simkatu_infant_lap_interactions",
            "infant_lap_interactions",
            "infant lap interactions",
            "lap reading for infants & reading while infants nap on laps",
            "lap reading for infants",
            "reading while infants nap on laps",
            "lap-reading-for-121264123",
        ],
        "name": "Lap Reading for Infants & Reading While Infants Nap on Laps",
        "creator": "simkatu",
        "mod_title": "Lap Reading for Infants & Reading While Infants Nap on Laps",
        "override_mod_title": True,
        "version": "2025.11.26",
        "links": [
            ("Patreon (공식)", "lap reading for infants & reading while infants nap on laps | simkatu", "https://www.patreon.com/simkatu/posts/lap-reading-for-121264123"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_read_snuggle_toddlerbed.package",
            "simkatu_read_snuggle_toddlerbed",
            "read_snuggle_toddlerbed",
            "read and snuggle on toddler bed",
            "read-and-snuggle-139398872",
        ],
        "name": "Read and Snuggle on Toddler Bed",
        "creator": "simkatu",
        "mod_title": "Read and Snuggle on Toddler Bed",
        "override_mod_title": True,
        "version": "2025.09.21",
        "links": [
            ("Patreon (공식)", "read and snuggle on toddler bed | simkatu", "https://www.patreon.com/simkatu/posts/read-and-snuggle-139398872"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_infants_toddlers_play_toys_on_highchairs_cribs.package",
            "simkatu_infants_toddlers_play_toys_on_highchairs_cribs",
            "infants_toddlers_play_toys_on_highchairs_cribs",
            "play_toys_on_highchairs_cribs",
            "playing with toys on highchairs and cribs",
            "playing with toys on high chair and cribs",
            "playing-with-on-132837938",
        ],
        "name": "Playing with Toys on Highchairs and Cribs",
        "creator": "simkatu",
        "mod_title": "Playing with Toys on Highchairs and Cribs",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("Patreon (공식)", "playing with toys on highchairs and cribs | simkatu", "https://www.patreon.com/simkatu/posts/playing-with-on-132837938"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_override_gradeschool_homework.package",
            "simkatu_override_gradeschool_homework",
            "override_gradeschool_homework",
            "gradeschool_homework",
            "homework override",
        ],
        "name": "Homework Override",
        "creator": "simkatu",
        "mod_title": "Homework Override",
        "override_mod_title": True,
        "version": "2026.03.20",
        "links": [
            ("Patreon (공식)", "kids interaction pack + homework override | simkatu", "https://www.patreon.com/simkatu/posts/kids-interaction-125422688"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_kids_interactions_pack_v1_ea_homework.package",
            "simkatu_kids_interactions_pack_v1_ea_homework",
            "simkatu_kids_interactions_pack_v2_custom_homework.package",
            "simkatu_kids_interactions_pack_v2_custom_homework",
            "kids_interactions_pack_v1_ea_homework",
            "kids_interactions_pack_v2_custom_homework",
            "kids_interactions_pack",
            "kids interaction pack",
            "kids-interaction-125422688",
        ],
        "name": "Kids Interaction Pack",
        "creator": "simkatu",
        "mod_title": "Kids Interaction Pack",
        "override_mod_title": True,
        "version": "2026.03.20",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Kids Interaction Pack 버전을 선택해 주세요. (v1 EA Homework / v2 Custom Homework 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_kids_interactions_pack_v1_ea_homework.package",
                "label": "kids_interactions_pack_v1_ea_homework (EA 기본 숙제 버전 · 택1)",
                "match_tokens": ["v1_ea_homework"],
            },
            {
                "file_name": "simkatu_kids_interactions_pack_v2_custom_homework.package",
                "label": "kids_interactions_pack_v2_custom_homework (커스텀 숙제 버전 · 택1)",
                "match_tokens": ["v2_custom_homework"],
            },
        ],
        "links": [
            ("Patreon (공식)", "kids interaction pack + homework override | simkatu", "https://www.patreon.com/simkatu/posts/kids-interaction-125422688"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_givemedicine_v1_sickness_gtw.package",
            "simkatu_givemedicine_v1_sickness_gtw",
            "simkatu_givemedicine_v2_sickness_ailments_gtw_ebn.package",
            "simkatu_givemedicine_v2_sickness_ailments_gtw_ebn",
            "givemedicine_v1_sickness_gtw",
            "givemedicine_v2_sickness_ailments_gtw_ebn",
            "simkatu_givemedicine",
            "give medicine to treat sickness and ailments",
            "give-medicine-to-160426834",
        ],
        "name": "Give Medicine to Treat Sickness and Ailments",
        "creator": "simkatu",
        "mod_title": "Give Medicine to Treat Sickness and Ailments",
        "override_mod_title": True,
        "version": "2026.06.07",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 Give Medicine 버전을 선택해 주세요. (v1 Sickness GTW / v2 Sickness & Ailments GTW+EBN 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "simkatu_giveMedicine_v1_sickness_GTW.package",
                "label": "giveMedicine_v1_sickness_GTW (질병 전용 · GTW · 택1)",
                "match_tokens": ["v1_sickness_gtw"],
            },
            {
                "file_name": "simkatu_giveMedicine_v2_sickness_ailments_GTW_EBN.package",
                "label": "giveMedicine_v2_sickness_ailments_GTW_EBN (질병+질환 · GTW+EBN · 택1)",
                "match_tokens": ["v2_sickness_ailments_gtw_ebn"],
            },
        ],
        "links": [
            ("Patreon (공식)", "give medicine to treat sickness and ailments | simkatu", "https://www.patreon.com/simkatu/posts/give-medicine-to-160426834"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_functional_pacifier_v2.package",
            "simkatu_functional_pacifier_v2",
            "simkatu_functional_pacifier.package",
            "simkatu_functional_pacifier",
            "functional_pacifier_v2",
            "functional_pacifier",
            "functional pacifier",
            "functional-2-0-119983715",
        ],
        "name": "Functional Pacifier",
        "creator": "simkatu",
        "mod_title": "Functional Pacifier",
        "override_mod_title": True,
        "version": "2",
        "links": [
            ("Patreon (공식)", "functional pacifier 2.0 | simkatu", "https://www.patreon.com/simkatu/posts/functional-2-0-119983715"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_functional_stroller_syb_helios.package",
            "simkatu_functional_stroller_syb_helios",
            "functional_stroller_syb_helios",
            "functional stroller_syb_helios",
            "syb_helios",
            "functional strollers by syboulette - helios",
        ],
        "name": "Functional Strollers By Syboulette - Helios",
        "creator": "simkatu",
        "mod_title": "Functional Strollers By Syboulette - Helios",
        "override_mod_title": True,
        "version": "2026.03.25",
        "links": [
            ("Patreon (공식)", "functional strollers by syboulette | simkatu", "https://www.patreon.com/simkatu/posts/functional-by-152419156"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_functional_stroller_syb_charles.package",
            "simkatu_functional_stroller_syb_charles",
            "functional_stroller_syb_charles",
            "functional stroller_syb_charles",
            "syb_charles",
            "functional strollers by syboulette - charles",
        ],
        "name": "Functional Strollers By Syboulette - Charles",
        "creator": "simkatu",
        "mod_title": "Functional Strollers By Syboulette - Charles",
        "override_mod_title": True,
        "version": "2026.03.25",
        "links": [
            ("Patreon (공식)", "functional strollers by syboulette | simkatu", "https://www.patreon.com/simkatu/posts/functional-by-152419156"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_functional_stroller_syb_enchanted_dreams.package",
            "simkatu_functional_stroller_syb_enchanted_dreams",
            "functional_stroller_syb_enchanted_dreams",
            "functional stroller_syb_enchanted_dreams",
            "syb_enchanted_dreams",
            "functional strollers by syboulette - enchanted dreams",
        ],
        "name": "Functional Strollers By Syboulette - Enchanted Dreams",
        "creator": "simkatu",
        "mod_title": "Functional Strollers By Syboulette - Enchanted Dreams",
        "override_mod_title": True,
        "version": "2026.03.25",
        "links": [
            ("Patreon (공식)", "functional strollers by syboulette | simkatu", "https://www.patreon.com/simkatu/posts/functional-by-152419156"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_functional_stroller_gameanim_override.package",
            "simkatu_functional_stroller_gameanim_override",
            "functional_stroller_gameanim_override",
            "functional stroller - animation override",
            "functional stroller animation override",
        ],
        "name": "Functional Stroller - Animation Override",
        "creator": "simkatu",
        "mod_title": "Functional Stroller - Animation Override",
        "override_mod_title": True,
        "version": "2026.03.07",
        "links": [
            ("Patreon (공식)", "functional stroller for infants | simkatu", "https://www.patreon.com/simkatu/posts/functional-for-149952231"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simkatu_functional_stroller.package",
            "simkatu_functional_stroller",
            "functional_stroller",
            "functional stroller for infants",
            "functional stroller",
            "functional-for-149952231",
        ],
        "name": "Functional Stroller",
        "creator": "simkatu",
        "mod_title": "Functional Stroller",
        "override_mod_title": True,
        "version": "2026.03.07",
        "links": [
            ("Patreon (공식)", "functional stroller for infants | simkatu", "https://www.patreon.com/simkatu/posts/functional-for-149952231"),
            ("Patreon 채널", "simkatu Official Patreon", "https://www.patreon.com/simkatu")
        ]
    },
    {
        "keywords": [
            "simplyanjuta_nomakeupnoacc_onrandomizedsims.package",
            "simplyanjuta_nomakeupnoacc_onrandomizedsims",
            "nomakeupnoacc_onrandomizedsims",
            "no make-up & no accessories on randomized sims",
            "no make-up no accessories on randomized sims",
        ],
        "name": "No Make-Up & No Accessories on Randomized Sims",
        "creator": "SimplyAnjuta",
        "mod_title": "No Make-Up & No Accessories on Randomized Sims",
        "override_mod_title": True,
        "version": "2026.05.13",
        "links": [
            ("Tumblr (공식)", "CAS Mod - No Make-Up & No Accessories on Randomized Sims | SimplyAnjuta", "https://www.tumblr.com/simplyanjuta/669037700728373248/cas-mod-no-make-up-no-accessories-on"),
            ("CurseForge (공식)", "No Make-Up & No Accessories on Randomized Sims | SimplyAnjuta", "https://www.curseforge.com/sims4/mods/no-make-up-no-accessories-on-randomized-sims")
        ]
    },
    {
        "keywords": [
            "turbodriver_simulationtimelineunclogger.ts4script",
            "turbodriver_simulationtimelineunclogger",
            "simulationtimelineunclogger",
            "simulation_timeline_unclogger",
            "simulation timeline unclogger",
            "simulation unclogger",
        ],
        "name": "Simulation Unclogger",
        "creator": "TURBODRIVER",
        "mod_title": "Simulation Unclogger",
        "override_mod_title": True,
        "version": "2022.09.10",
        "links": [
            ("CurseForge (공식)", "Simulation Unclogger | TURBODRIVER", "https://www.curseforge.com/sims4/mods/simulation-unclogger")
        ]
    },
    {
        "keywords": [
            "kayaker_gtw_aliensreloaded",
            "aliensreloaded",
            "aliens_reloaded",
            "aliens reloaded",
            "aliens-reloaded",
            "onemorekayaker",
        ],
        "name": "Aliens Reloaded",
        "creator": "OneMoreKayaker",
        "mod_title": "Aliens Reloaded",
        "override_mod_title": True,
        "version": "4.0.4",
        "links": [
            ("Itch.io (공식)", "Aliens Reloaded | OneMoreKayaker", "https://onemorekayaker.itch.io/aliens-reloaded")
        ]
    },
    {
        "keywords": [
            "kemzima_politicalworld",
            "politicalworld",
            "political_world",
            "political world",
            "political-world",
            "kemzima",
        ],
        "name": "Political World",
        "creator": "KemZima",
        "mod_title": "Political World",
        "override_mod_title": True,
        "version": "8.1",
        "links": [
            ("KemZima (공식)", "Political World | KemZima", "https://kemzimamods.com/political-world-mod/political-world-realistic-version-download-page/")
        ]
    },
    {
        "keywords": [
            "sims4_aichat_byok_addon.ts4script",
            "s4m_ai_dialogue_moodlets.package",
            "sims4_aichat_byok_addon",
            "s4m_ai_dialogue_moodlets",
            "aichat_byok",
            "byok_addon",
            "sims 4 ai chat byok addon",
        ],
        "name": "Sims 4 AI Chat BYOK Addon",
        "creator": "lvl2032",
        "mod_title": "Sims 4 AI Chat BYOK Addon",
        "override_mod_title": True,
        "version": "2.7.0 (핫픽스)",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 본체 + 감정 무드렛 패키지 2개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (2개 파일 모두 다운로드)",
                "description": "Sims4_AIChat_BYOK_Addon (.ts4script)과 S4m_AI_Dialogue_Moodlets.package 2개 파일을 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "아래 2개 파일 중 원하는 항목만 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {
                "file_name": "Sims4_AIChat_BYOK_Addon.ts4script",
                "label": "Sims 4 AI Chat BYOK Addon 본체 (.ts4script)",
                "member_prefixes": ["sims4_aichat_byok_addon"],
            },
            {
                "file_name": "S4m_AI_Dialogue_Moodlets.package",
                "label": "S4m_AI_Dialogue_Moodlets (감정 무드렛 패키지 · 선택)",
            },
        ],
        "links": [
            ("제작자 공식 사이트", "S4m AI Chat BYOK 공식 배포 페이지", "https://s4m-byok.prmptplus.chatgpt.site/"),
            ("디시인사이드", "Sims 4 AI Chat BYOK Addon v2.9.4 | lvl2032", "https://gall.dcinside.com/mgallery/board/view/?id=sims&no=281508"),
        ]
    },
    {
        "keywords": ["sims4_ai_chat.ts4script", "sims4_ai_chat", "sims 4 ai chat", "sims4aichat", "mod ai chat"],
        "name": "Sims 4 AI Chat",
        "creator": "Virtual Consciousness Labs",
        "mod_title": "Sims 4 AI Chat",
        "version": "2.7.0",
        "links": [
            ("Patreon (공식)", "Sims 4 AI Chat v2.9.4 | Virtual Consciousness Labs", "https://www.patreon.com/VirtualConsciousnessLabs/posts/sims-4-ai-chat-9-178225485"),
            ("제작자 공식 사이트", "Sims 4 AI Chat | Virtual Consciousness Labs", "https://sims4ai.virtualconscious.com/#install"),
            ("Patreon 채널", "Virtual Consciousness Labs Official Patreon", "https://www.patreon.com/VirtualConsciousnessLabs"),
        ]
    },
    {
        "keywords": ["khlas_males_interactions", "males_interactions", "males interaction", "males interactions"],
        "name": "Males Interactions",
        "creator": "Khlas",
        "mod_title": "Males Interactions",
        "version": "2.0",
        "is_early_access": True,
        "links": [
            ("Patreon (선배포)", "KMI 2.0 + WW anims + others | Khlas", "https://www.patreon.com/khlas/posts/kmi-2-0-ww-anims-176644523"),
            ("Patreon 채널", "Khlas Official Patreon", "https://www.patreon.com/khlas")
        ]
    },
    {
        "keywords": ["skarrd_perverted_expansion_pack", "perverted_expansion_pack", "perverted expansion pack"],
        "name": "Perverted Expansion Pack",
        "creator": "Skarrd",
        "mod_title": "Perverted Expansion Pack",
        "version": "3.0.1",
        "requires_option_modal": True,
        "option_modal_mode": "pep_channel",
        "option_modal_prompt": "Perverted Expansion Pack 배포 버전을 선택해 주세요. (무료 버전 v3.0.1 자동 업데이트 / 선배포 버전 v4.9.0 수동 확인)",
        "option_presets": [
            {
                "file_name": "pep_channel:free",
                "channel": "free",
                "label": "무료 버전 (LoversLab v3.0.1 · 자동 업데이트)",
                "description": "공식 무료 공개 배포판(v3.0.1) 기준으로 버전을 비교하고 자동 업데이트를 활성화합니다.",
            },
            {
                "file_name": "pep_channel:paid",
                "channel": "paid",
                "label": "선배포 버전 (v4.9.0 · 수동 확인)",
                "description": "선배포 버전(v4.9.0) 기준으로 자동 다운로드를 실행하지 않고 '수동 확인' 상태를 유지합니다.",
            },
        ],
        "release_notes": "Perverted Expansion Pack 무료 공개 배포판(v3.0.1) · 자동 업데이트 지원",
        "links": [
            ("LoversLab (공식)", "Skarrd's Perverted Expansion Pack | Skarrd", "https://www.loverslab.com/files/file/24771-skarrds-perverted-expansion-pack/")
        ],
        "paid_version": "4.9.0",
        "paid_links": [
            ("Patreon (선배포)", "Skarrd's Perverted Expansion Pack v4.9.0 | Skarrd", "https://www.patreon.com/u82804528/posts/perverted-pack-177030219")
        ],
    },
    {
        "keywords": ["cumshine", "spent_cumshine"],
        "name": "Cumshine",
        "creator": "Spent",
        "mod_title": "Cumshine",
        "version": "2026.12.23",
        "links": [
            ("Wicked.cc (공식)", "Cumshine (2026.12.23) | Spent", "https://wicked.cc/mods/spent/cumshine/"),
            ("Patreon 채널", "Spent Official Patreon", "https://www.patreon.com/Spent")
        ]
    },
    {
        "keywords": [
            "fitnesscontrols-limits",
            "fitnesscontrols_limits",
            "fitness controls limits",
            "limits-1.75x",
            "limits-3.00x",
            "limits-5.00x",
        ],
        "name": "Fitness Controls - Limits (애드온)",
        "creator": "roBurky",
        "mod_title": "Fitness Controls - Limits",
        "version": "2.0.12.0",
        "links": [
            ("Itch.io (공식)", "Fitness Controls Limits Addon | roBurky", "https://roburky.itch.io/sims4-fitness")
        ]
    },
    {
        "keywords": ["fitnesscontrols", "fitness controls"],
        "name": "Fitness Controls",
        "creator": "roBurky",
        "mod_title": "Fitness Controls",
        "version": "2.0.12.0",
        "links": [
            ("Itch.io (공식)", "Fitness Controls | roBurky", "https://roburky.itch.io/sims4-fitness")
        ]
    },
    {
        "keywords": ["lot51_core.ts4script", "lot51_core", "lot 51 core library", "lot51 core library"],
        "name": "Lot 51 Core Library",
        "creator": "Lot 51",
        "mod_title": "Lot 51 Core Library",
        "version": "1.43.1",
        "links": [
            ("제작자 공식 사이트", "Lot 51 Core Library | Lot 51", "https://lot51.cc/core"),
            ("CurseForge (공식)", "Lot 51 Core Library - CurseForge", "https://www.curseforge.com/sims4/mods/lot-51-core-library")
        ]
    },
    {
        "keywords": ["xmlinjector_script.ts4script", "xmlinjector", "xml_injector", "xml injector"],
        "name": "XML Injector",
        "creator": "Scumbumbo",
        "mod_title": "XML Injector",
        "version": "4.2",
        "links": [
            ("공식 웹사이트", "Scumbumbo Mods XML Injector", "https://scumbumbomods.com/xml-injector"),
            ("CurseForge", "CurseForge XML Injector", "https://www.curseforge.com/sims4/mods/xml-injector")
        ]
    },
    {
        "keywords": [
            "lumpinou_rpo_collection_m00_corelibrary_required.ts4script",
            "lumpinou_rpo_collection",
            "rpo_collection_m",
            "rpo_collection",
            "relationship & pregnancy overhaul",
            "relationship and pregnancy overhaul",
        ],
        "name": "Relationship & Pregnancy Overhaul (RPO Collection)",
        "creator": "Lumpinou",
        "mod_title": "Relationship & Pregnancy Overhaul (RPO Collection)",
        "version": "3",
        "links": [
            ("Patreon (공식)", "[Mod] Relationship & Pregnancy Overhaul, ALL-FILES-IN-ONE-CLICK | Lumpinou", "https://www.patreon.com/lumpinou/posts/mod-relationship-75983577"),
            ("Patreon 채널", "Lumpinou Official Patreon", "https://www.patreon.com/lumpinou")
        ],
    },
    {
        "keywords": ["lumpinou_toolbox.ts4script", "lumpinou_toolbox", "lumpinous_toolbox", "lumpinou's toolbox"],
        "name": "Lumpinou's Toolbox",
        "creator": "Lumpinou",
        "mod_title": "Lumpinou's Toolbox (Script Library)",
        "version": "6",
        "links": [
            ("Patreon (공식)", "[Mod] Lumpinou's Toolbox - Script Library-Mod - Sims 4", "https://www.patreon.com/lumpinou/posts/mod-lumpinous-4-86658397")
        ]
    },
    {
        "keywords": ["lumpinou_contextualsocialinteractions.package", "contextualsocialinteractions", "contextual_social_interactions", "contextual social interactions", "lumpinou_contextualsocialinteractions"],
        "name": "Lumpinou_ContextualSocialInteractions",
        "creator": "Lumpinou",
        "mod_title": "Contextual Social Interactions",
        "version": "2026.02.05",
        "links": [
            ("Patreon (공식)", "[Mod] Contextual Social Interactions - Sims 4", "https://www.patreon.com/lumpinou/posts/mod-contextual-4-40485793")
        ]
    },
    {
        "keywords": ["talentsweaknesses_core_(required).package", "talentsweaknesses", "talents_weaknesses", "talentsandweaknesses", "talents & weaknesses", "talents and weaknesses"],
        "name": "Lumpinou Talents & Weaknesses",
        "creator": "Lumpinou",
        "mod_title": "Talents & Weaknesses",
        "version": "2026.04.03",
        "links": [
            ("Patreon (공식)", "[Mod] Talents & Weaknesses | Lumpinou", "https://www.patreon.com/lumpinou/posts/mod-talents-51561971")
        ]
    },
    {
        "keywords": [
            "lumpinou_firstimpressions_withtimedecay_3days_(required).package",
            "lumpinou_firstimpressions_notimedecay_(required).package",
            "lumpinou_firstimpressions_notimedecay_(donotdelete).package",
            "lumpinou_firstimpressions",
            "firstimpressions",
            "first_impressions",
            "first impressions",
        ],
        "name": "First Impressions",
        "creator": "Lumpinou",
        "mod_title": "First Impressions",
        "version": "1",
        "requires_option_modal": True,
        "option_modal_prompt": "First Impressions 본체 버전(택1)과 함께 설치할 세부 옵션 파일을 선택해 주세요.",
        "option_presets": [
            {
                "file_name": "Lumpinou_FirstImpressions_WithTimeDecay_3days.zip",
                "label": "WithTimeDecay (3일 경과 시 첫인상 소멸 · 기본)",
                "match_tokens": ["withtimedecay"],
            },
            {
                "file_name": "Lumpinou_FirstImpressions_NoTimeDecay.zip",
                "label": "NoTimeDecay (시간 경과 소멸 없음 · 새 감정 발생 시만 변경)",
                "match_tokens": ["notimedecay"],
            },
        ],
        "optional_addons": [
            {
                "file_name": "Lumpinou_FirstImpressions_Optional_IntroTypeMatters.package",
                "label": "IntroTypeMatters (첫인사 유형이 첫인상에 영향 · 선택)",
            },
            {
                "file_name": "Lumpinou_FirstImpressions_Optional_PostConversationMoodlets.package",
                "label": "PostConversationMoodlets (대화 후 첫인상 무드렛 부여 · 선택)",
            },
        ],
        "links": [
            ("Patreon (공식)", "[Mod] First Impressions | Lumpinou", "https://www.patreon.com/lumpinou/posts/mod-first-sims-4-44832679")
        ]
    },
    {
        "keywords": ["lumpinou_moodpackmod", "moodpackmod", "mood pack mod"],
        "name": "Lumpinou_MoodPackMod",
        "creator": "Lumpinou",
        "mod_title": "Mood Pack Mod",
        "version": "1.677",
        "links": [
            ("Patreon (공식)", "[Mod] Lumpinou's Mood Pack Mod | Lumpinou", "https://www.patreon.com/lumpinou/posts/mod-lumpinous-43759541"),
            ("CurseForge", "Mood Pack : New Moods for your Sims - The Sims 4 Mods", "https://www.curseforge.com/sims4/mods/mood-pack")
        ]
    },
    {
        "keywords": [
            "lumpinou_roadtoromance_bg_(nolovestruckep)",
            "lumpinou_roadtoromance_bg",
            "roadtoromance_bg",
            "nolovestruckep",
        ],
        "name": "Lumpinou_RoadToRomance_BG_(NoLovestruckEp)",
        "creator": "Lumpinou",
        "mod_title": "Road To Romance (BG / No Lovestruck EP)",
        "version": "2025.02.02",
        "links": [
            ("Patreon (공식)", "[Mod] Road to Romance - Lovestruck Edition - OR - BG Ver | Lumpinou", "https://www.patreon.com/lumpinou/posts/mod-road-to-or-4-39785932")
        ]
    },
    {
        "keywords": [
            "lumpinou_roadtoromance_lovestruckep",
            "lumpinou_roadtoromance",
            "roadtoromance",
            "road to romance",
        ],
        "name": "Lumpinou_RoadToRomance",
        "creator": "Lumpinou",
        "mod_title": "Road To Romance",
        "version": "2025.02.02",
        "links": [
            ("Patreon (공식)", "[Mod] Road to Romance - Lovestruck Edition - OR - BG Ver | Lumpinou", "https://www.patreon.com/lumpinou/posts/mod-road-to-or-4-39785932")
        ]
    },
    {
        "keywords": [
            "lumpinou_lawanddisorder.ts4script",
            "lumpinou_lawanddisorder.package",
            "lumpinou_lawanddisorder",
            "lawanddisorder",
            "law_and_disorder",
            "law and disorder",
            "law & disorder",
        ],
        "name": "Law and Disorder",
        "creator": "Lumpinou",
        "mod_title": "Law and Disorder",
        "version": "2025.11.03",
        "links": [
            ("Patreon (공식)", "[Mod] Law & Disorder - Maxis-Match Crime & Justice System | Lumpinou", "https://www.patreon.com/lumpinou/posts/mod-law-disorder-140597715")
        ]
    },
    {
        "keywords": ["restrictedromance_bypolarbearsims", "restrictedromance"],
        "name": "RestrictedRomance By Polarbearsims",
        "creator": "Polarbearsims",
        "mod_title": "RestrictedRomance By Polarbearsims",
        "version": "2022.08.09",
        "links": [
            ("ModTheSims", "Have Some Personality Please! | Polarbearsims", "https://modthesims.info/d/594573/have-some-personality-please.html")
        ]
    },
    {
        "keywords": ["sims_learninfo_bypolarbearsims", "sims_learninfo"],
        "name": "Sims LearnInfo By Polarbearsims",
        "creator": "Polarbearsims",
        "mod_title": "Sims LearnInfo By Polarbearsims",
        "version": "2025.05.24",
        "links": [
            ("ModTheSims", "Have Some Personality Please! | Polarbearsims", "https://modthesims.info/d/594573/have-some-personality-please.html")
        ]
    },
    {
        "keywords": [
            "personalityplease!_catsdogs_bypolarbearsims",
            "personalityplease_catsdogs_bypolarbearsims",
            "personality_please_catsdogs",
            "personalityplease!_catsdogs",
            "personalityplease_catsdogs",
        ],
        "name": "PersonalityPlease!_CatsDogs_ByPolarbearsims",
        "creator": "Polarbearsims",
        "mod_title": "Personality Please! - Cats & Dogs By Polarbearsims",
        "version": "2025.05.26",
        "links": [
            ("ModTheSims", "Have Some Personality Please! | Polarbearsims", "https://modthesims.info/d/594573/have-some-personality-please.html")
        ]
    },
    {
        "keywords": [
            "personality_please!_toddlers_by_polarbearsims",
            "personality_please_toddlers_by_polarbearsims",
            "personalityplease_toddlers",
            "personality_please!_toddlers",
            "personality_please_toddlers",
        ],
        "name": "Personality_Please!_Toddlers_By_Polarbearsims",
        "creator": "Polarbearsims",
        "mod_title": "Personality Please! - Toddlers By Polarbearsims",
        "version": "2025.05.24",
        "links": [
            ("ModTheSims", "Have Some Personality Please! | Polarbearsims", "https://modthesims.info/d/594573/have-some-personality-please.html")
        ]
    },
    {
        "keywords": [
            "personality_please_woohoo-tryforbabyrestricted_bypolarbearsims",
            "woohoo-tryforbabyrestricted",
            "tryforbabyrestricted",
            "woohoo_tryforbabyrestricted",
        ],
        "name": "Personality_Please_Woohoo-TryForBabyRestricted_ByPolarbearsims",
        "creator": "Polarbearsims",
        "mod_title": "Personality Please! - Woohoo & Try For Baby Restricted By Polarbearsims",
        "version": "2023.10.26",
        "links": [
            ("ModTheSims", "Have Some Personality Please! | Polarbearsims", "https://modthesims.info/d/594573/have-some-personality-please.html")
        ]
    },
    {
        "keywords": [
            "personalityplease_meaninteractions_bypolarbearsims",
            "personality_please_meaninteractions",
            "personalityplease_meaninteractions",
            "meaninteractions_bypolarbearsims",
        ],
        "name": "PersonalityPlease_MeanInteractions_ByPolarbearsims",
        "creator": "Polarbearsims",
        "mod_title": "Personality Please! - Mean Interactions By Polarbearsims",
        "version": "2025.05.24",
        "links": [
            ("ModTheSims", "Have Some Personality Please! | Polarbearsims", "https://modthesims.info/d/594573/have-some-personality-please.html")
        ]
    },
    {
        "keywords": ["personality_please", "personalityplease"],
        "name": "Personality Please! By Polarbearsims",
        "creator": "Polarbearsims",
        "mod_title": "Personality Please! By Polarbearsims",
        "version": "2025.05.24",
        "links": [
            ("ModTheSims", "Have Some Personality Please! | Polarbearsims", "https://modthesims.info/d/594573/have-some-personality-please.html")
        ]
    },
    {
        "keywords": [
            "disl_to_nooutfitchangepromoted.package",
            "disl_to_nooutfitchangepromoted.ts4script",
            "disl_to_nooutfitchangepromoted",
            "nooutfitchangepromoted",
            "no outfit change when promoted",
        ],
        "name": "Townies & Outfits - No Outfit Change When Promoted",
        "creator": "Down-In-Simsland",
        "mod_title": "Townies & Outfits - No Outfit Change When Promoted",
        "version": "2025.09.27",
        "links": [
            ("SimFileShare", "DISL_TO_NoOutfitChangePromoted | Down-In-Simsland", "https://www.simfileshare.net/download/5174540/")
        ]
    },
    {
        "keywords": [
            "disl_c_fireandwood.package",
            "disl_c_fireandwood",
            "fireandwood",
            "fire and wood",
            "castaway life - fire and wood",
        ],
        "name": "Castaway Life - Fire and Wood",
        "creator": "Down-In-Simsland",
        "mod_title": "Castaway Life - Fire and Wood",
        "override_mod_title": True,
        "version": "2025.09.27",
        "links": [
            ("SimFileShare", "DISL_C_FireAndWood | Down-In-Simsland", "https://www.simfileshare.net/download/5194316/"),
            ("Tumblr (공식)", "Castaway Life | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961699450175488/castaway-life"),
        ]
    },
    {
        "keywords": [
            "disl_c_beachtreasures.package",
            "disl_c_beachtreasures",
            "beachtreasures",
            "beach treasures",
            "castaway life - beach treasures",
        ],
        "name": "Castaway Life - Beach Treasures",
        "creator": "Down-In-Simsland",
        "mod_title": "Castaway Life - Beach Treasures",
        "override_mod_title": True,
        "version": "2025.07.19",
        "links": [
            ("SimFileShare", "DISL_C_BeachTreasures | Down-In-Simsland", "https://www.simfileshare.net/download/5194317/"),
            ("Tumblr (공식)", "Castaway Life | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961699450175488/castaway-life"),
        ]
    },
    {
        "keywords": [
            "disl_c_phonebattery.package",
            "disl_c_phonebattery.ts4script",
            "disl_c_phonebattery.zip",
            "disl_c_phonebattery",
            "phonebattery",
            "phone battery",
            "castaway life - phone battery",
        ],
        "name": "Castaway Life - Phone Battery",
        "creator": "Down-In-Simsland",
        "mod_title": "Castaway Life - Phone Battery",
        "override_mod_title": True,
        "version": "2025.02.27",
        "links": [
            ("SimFileShare", "DISL_C_PhoneBattery | Down-In-Simsland", "https://www.simfileshare.net/download/5194320/"),
            ("Tumblr (공식)", "Castaway Life | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961699450175488/castaway-life"),
        ]
    },
    {
        "keywords": [
            "disl_c_dyecreationwooldyeing.package",
            "disl_c_dyecreationwooldyeing",
            "dyecreationwooldyeing",
            "dye creation and wool dyeing",
            "castaway life - dye creation and wool dyeing",
        ],
        "name": "Castaway Life - Dye Creation and Wool Dyeing",
        "creator": "Down-In-Simsland",
        "mod_title": "Castaway Life - Dye Creation and Wool Dyeing",
        "override_mod_title": True,
        "version": "2025.03.08",
        "links": [
            ("SimFileShare", "DISL_C_DyeCreationWoolDyeing | Down-In-Simsland", "https://www.simfileshare.net/download/5194319/"),
            ("Tumblr (공식)", "Castaway Life | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961699450175488/castaway-life"),
        ]
    },
    {
        "keywords": [
            "disl_c_campfirefood.package",
            "disl_c_campfirefood",
            "campfirefood",
            "campfire food replacement",
            "castaway life - campfire food replacement",
        ],
        "name": "Castaway Life - Campfire Food Replacement",
        "creator": "Down-In-Simsland",
        "mod_title": "Castaway Life - Campfire Food Replacement",
        "override_mod_title": True,
        "version": "2025.09.27",
        "links": [
            ("SimFileShare", "DISL_C_CampfireFood | Down-In-Simsland", "https://www.simfileshare.net/download/5194318/"),
            ("Tumblr (공식)", "Castaway Life | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961699450175488/castaway-life"),
        ]
    },
    {
        "keywords": [
            "disl_c_showersink.package",
            "disl_c_showersink",
            "showersink",
            "shower at sink",
            "castaway life - shower at sink",
        ],
        "name": "Castaway Life - Shower at Sink",
        "creator": "Down-In-Simsland",
        "mod_title": "Castaway Life - Shower at Sink",
        "override_mod_title": True,
        "version": "2025.03.08",
        "links": [
            ("SimFileShare", "DISL_C_ShowerSink | Down-In-Simsland", "https://www.simfileshare.net/download/5186477/"),
            ("Tumblr (공식)", "Castaway Life | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961699450175488/castaway-life"),
        ]
    },
    {
        "keywords": [
            "disl_diy_core.package",
            "disl_diy_core.ts4script",
            "disl_diy_core.zip",
            "disl_diy_core",
            "do it yourself - core mod",
            "do it yourself core mod",
        ],
        "name": "Do it Yourself - Core Mod",
        "creator": "Down-In-Simsland",
        "mod_title": "Do it Yourself - Core Mod",
        "override_mod_title": True,
        "version": "2025.02.26",
        "links": [
            ("SimFileShare", "DISL_DIY_Core | Down-In-Simsland", "https://www.simfileshare.net/download/5194803/"),
            ("Tumblr (공식)", "Do it Yourself | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961661885038592/do-it-yourself"),
        ]
    },
    {
        "keywords": [
            "disl_diy_fabricationwoodworkingtable.package",
            "disl_diy_fabricationwoodworkingtable",
            "fabricationwoodworkingtable",
            "fabrication at the woodworking table",
            "do it yourself - fabrication at the woodworking table",
        ],
        "name": "Do it Yourself - Fabrication at the Woodworking Table",
        "creator": "Down-In-Simsland",
        "mod_title": "Do it Yourself - Fabrication at the Woodworking Table",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_DIY_FabricationWoodworkingTable | Down-In-Simsland", "https://www.simfileshare.net/download/5194806/"),
            ("Tumblr (공식)", "Do it Yourself | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961661885038592/do-it-yourself"),
        ]
    },
    {
        "keywords": [
            "disl_diy_morewoodworks.package",
            "disl_diy_morewoodworks",
            "morewoodworks",
            "more woodworks",
            "do it yourself - more woodworks",
        ],
        "name": "Do it Yourself - More Woodworks",
        "creator": "Down-In-Simsland",
        "mod_title": "Do it Yourself - More Woodworks",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_DIY_MoreWoodworks | Down-In-Simsland", "https://www.simfileshare.net/download/5194804/"),
            ("Tumblr (공식)", "Do it Yourself | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961661885038592/do-it-yourself"),
        ]
    },
    {
        "keywords": [
            "disl_diy_morefabrication.package",
            "disl_diy_morefabrication",
            "morefabrication",
            "more fabrication",
            "do it yourself - more fabrication",
        ],
        "name": "Do it Yourself - More Fabrication",
        "creator": "Down-In-Simsland",
        "mod_title": "Do it Yourself - More Fabrication",
        "override_mod_title": True,
        "version": "2026.02.18",
        "links": [
            ("SimFileShare", "DISL_DIY_MoreFabrication | Down-In-Simsland", "https://www.simfileshare.net/download/5194805/"),
            ("Tumblr (공식)", "Do it Yourself | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961661885038592/do-it-yourself"),
        ]
    },
    {
        "keywords": [
            "disl_diy_moreknits.package",
            "disl_diy_moreknits",
            "moreknits",
            "more knits",
            "do it yourself - more knits",
        ],
        "name": "Do it Yourself - More Knits",
        "creator": "Down-In-Simsland",
        "mod_title": "Do it Yourself - More Knits",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_DIY_MoreKnits | Down-In-Simsland", "https://www.simfileshare.net/download/5194807/"),
            ("Tumblr (공식)", "Do it Yourself | Down-In-Simsland", "https://down-in-simsland.tumblr.com/post/769961661885038592/do-it-yourself"),
        ]
    },
    {
        "keywords": [
            "[kuttoe] homeregions.zip",
            "[kuttoe] homeregions.package",
            "[kuttoe] homeregions.ts4script",
            "[kuttoe] homeregions",
            "kuttoe_homeregions",
            "homeregions",
            "home regions",
            "keep sims in home region",
            "keep-sims-in-home-region",
        ],
        "name": "Home Regions",
        "creator": "Kuttoe",
        "mod_title": "Home Regions",
        "override_mod_title": True,
        "version": "2026.12.19",
        "links": [
            ("Itch.io (공식)", "Home Regions | Kuttoe", "https://kuttoe.itch.io/keep-sims-in-home-region"),
            ("Itch.io 채널", "Kuttoe Official Itch.io", "https://kuttoe.itch.io/"),
        ]
    },
    {
        "keywords": [
            "[kuttoe] newcivicpolicies.zip",
            "[kuttoe] newcivicpolicies.package",
            "[kuttoe] newcivicpolicies.ts4script",
            "[kuttoe] newcivicpolicies",
            "kuttoe_newcivicpolicies",
            "newcivicpolicies",
            "new civic policies",
            "new-civic-policies",
        ],
        "name": "New Civic Policies",
        "creator": "Kuttoe",
        "mod_title": "New Civic Policies",
        "override_mod_title": True,
        "version": "2026.07.02",
        "links": [
            ("Itch.io (공식)", "New Civic Policies | Kuttoe", "https://kuttoe.itch.io/new-civic-policies"),
            ("Itch.io 채널", "Kuttoe Official Itch.io", "https://kuttoe.itch.io/"),
        ]
    },
    {
        "keywords": ["kallixer_removesimsfromconversation", "removesimsfromconversation"],
        "name": "Remove Sims From Conversation",
        "creator": "Kallixer",
        "mod_title": "Remove Sims From Conversation",
        "version": "2a",
        "links": [
            ("CurseForge (공식)", "Remove Sims from Conversation | Kallixer", "https://www.curseforge.com/sims4/mods/remove-sims-from-conversation")
        ]
    },
    {
        "keywords": [
            "natethel0ser_chatpackv2_lifestages.package",
            "natethel0ser_chatpackv2_babiesfamily.package",
            "natethel0ser_chatpackv2_lifestages",
            "natethel0ser_chatpackv2_babiesfamily",
            "natethel0ser_chatpackv2",
            "natethel0ser_chatpack",
            "chatpackv2_lifestages",
            "chatpackv2_babiesfamily",
            "chatpackv2",
            "chat pack v2",
            "chat pack.zip",
            "chat pack - more social interactions",
            "chat pack",
        ],
        "name": "Chat Pack",
        "creator": "NateTheL0ser",
        "mod_title": "Chat Pack - More Social Interactions for Your Sims",
        "version": "2",
        "links": [
            ("ModTheSims (공식)", "Chat Pack - More Social Interactions for Your Sims V2.0 | NateTheL0ser", "https://modthesims.info/d/627991/chat-pack-more-social-interactions-for-your-sims-v2-0-now-requires-xmlinjector.html")
        ]
    },
    {
        "keywords": ["lotharihoe_simspawnoverhaul", "simspawnoverhaul"],
        "name": "Sim Spawn Overhaul",
        "creator": "lotharihoe",
        "mod_title": "Sim Spawn Overhaul",
        "version": "3.0.3",
        "links": [
            ("CurseForge (공식)", "Sim Spawn Overhaul | lotharihoe", "https://www.curseforge.com/sims4/mods/sim-spawn-overhaul")
        ]
    },
    {
        "keywords": ["cas tuning add-on", "cas tuning base", "controlled position mod"],
        "name": "Controlled Position Mod (CAS Tuning)",
        "creator": "NORTHERN SIBERIA WINDS",
        "mod_title": "Controlled Position Mod (CAS Tuning)",
        "override_mod_title": True,
        "version": "2.3",
        "links": [
            ("Patreon (공식)", "CONTROLLED POSITION MOD | NORTHERN SIBERIA WINDS", "https://www.patreon.com/northernsiberiawinds/posts/controlled-mod-103628223")
        ]
    },
    {
        "keywords": [
            "!!!!![northern siberia winds] even better in-game lighting mod v1.1 average.package",
            "!!!!![northern siberia winds] even better in-game lighting mod v1.1 bright.package",
            "!!!!![northern siberia winds] even better in-game lighting mod v1.1 dark.package",
            "[northern siberia winds] even better in-game lighting mod v1.1 average",
            "[northern siberia winds] even better in-game lighting mod v1.1 bright",
            "[northern siberia winds] even better in-game lighting mod v1.1 dark",
            "[northern siberia winds] even better in-game lighting mod",
            "even better in-game lighting mod",
            "even_better_in-game_lighting_mod",
            "even better in game lighting mod",
        ],
        "name": "Even Better In-Game Lighting Mod",
        "creator": "NORTHERN SIBERIA WINDS",
        "mod_title": "Even Better In-Game Lighting Mod",
        "override_mod_title": True,
        "version": "1.1",
        "links": [
            ("Patreon (공식)", "EVEN BETTER IN-GAME LIGHTING MOD | NORTHERN SIBERIA WINDS", "https://www.patreon.com/northernsiberiawinds/posts/even-better-in-107494052")
        ]
    },
    {
        "keywords": [
            "!!![northern siberia winds] better in-game lighting mod v1.1 average base light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 average pale light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 average saturated light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 bright base light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 bright pale light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 bright saturated light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 dark base light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 dark pale light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 dark saturated light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 extra dark saturated light rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 average base dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 average pale dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 average saturated dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 bright base dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 bright pale dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 bright saturated dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 dark base dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 dark pale dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 dark saturated dark rooms.package",
            "!!![northern siberia winds] better in-game lighting mod v1.1 extra dark saturated dark rooms.package",
            "[northern siberia winds] better in-game lighting mod v1.1 average base light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 average pale light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 average saturated light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 bright base light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 bright pale light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 bright saturated light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 dark base light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 dark pale light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 dark saturated light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 extra dark saturated light rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 average base dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 average pale dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 average saturated dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 bright base dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 bright pale dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 bright saturated dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 dark base dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 dark pale dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 dark saturated dark rooms",
            "[northern siberia winds] better in-game lighting mod v1.1 extra dark saturated dark rooms",
            "[northern siberia winds] better in-game lighting mod",
            "better in-game lighting mod",
            "better_in-game_lighting_mod",
            "better in game lighting mod",
        ],
        "name": "Better In-Game Lighting Mod",
        "creator": "NORTHERN SIBERIA WINDS",
        "mod_title": "Better In-Game Lighting Mod",
        "override_mod_title": True,
        "version": "1.1",
        "links": [
            ("Patreon (공식)", "BETTER IN-GAME LIGHTING MOD v1.1 | NORTHERN SIBERIA WINDS", "https://www.patreon.com/northernsiberiawinds/posts/better-in-game-1-79174144")
        ]
    },
    {
        "keywords": [
            "[northern siberia winds] gentle cas lighting.package",
            "[northern siberia winds] gentle cas lighting",
            "northern_siberia_winds_gentle_cas_lighting",
            "gentle cas lighting mod",
            "gentle cas lighting",
            "gentle_cas_lighting",
        ],
        "name": "Gentle CAS Lighting",
        "creator": "NORTHERN SIBERIA WINDS",
        "mod_title": "Gentle CAS Lighting",
        "override_mod_title": True,
        "version": "2023.07.25",
        "links": [
            ("Patreon (공식)", "GENTLE CAS LIGHTING MOD | NORTHERN SIBERIA WINDS", "https://www.patreon.com/northernsiberiawinds/posts/gentle-cas-mod-61063863"),
            ("CurseForge (공식)", "Gentle CAS Lighting | NORTHERN SIBERIA WINDS", "https://www.curseforge.com/sims4/mods/gentle-cas-lighting")
        ]
    },
    {
        "keywords": ["simmattically_family_loadingscreen", "family_loadingscreen"],
        "name": "Family Loading Screen",
        "creator": "SimMattically",
        "mod_title": "Family Loading Screen",
        "version": "2026.02.16",
        "links": [
            ("Patreon (공식)", "Family Loading Screen | The Sims 4 | SimMattically", "https://www.patreon.com/SimMattically/posts/family-loading-4-150916961")
        ]
    },
    {
        "keywords": [
            "simmattically_refreshedmainmenu3_base.package",
            "simmattically_refreshedmainmenu3_defaultbackground_#e7f1bfe1a7b056c9.package",
            "simmattically_refreshedmainmenu3_optional_alternativelogo.package",
            "simmattically_originalgamebackgrounds_adventureawaits_#cf93f0a2e316dc05.package",
            "simmattically_originalgamebackgrounds_basegame_#cc2aaadd481bc64d.package",
            "simmattically_originalgamebackgrounds_businessesandhobbies_#d889e3a7f52a5e6b.package",
            "simmattically_originalgamebackgrounds_enchantedbynature_#c965e9e53405c62e.package",
            "simmattically_legacybackgrounds_ancestorface_#a3601061b8cf0bca.package",
            "simmattically_legacybackgrounds_arbour_#a7e3a673ae76cf5f.package",
            "simmattically_legacybackgrounds_chestnutridgerivera_#a26c7e0a79047620.package",
            "simmattically_legacybackgrounds_chestnutridgeriverb_#a26c7e0a79047623.package",
            "simmattically_legacybackgrounds_copperdalecreek_#2420e227dcd951b3.package",
            "simmattically_legacybackgrounds_copperdaleshack_#c42fceb070c239a7.package",
            "simmattically_legacybackgrounds_cozymovienight_#82ddcbad437236f9.package",
            "simmattically_legacybackgrounds_deadgrassisle_#69ca3514c0c3f823.package",
            "simmattically_legacybackgrounds_delta_#3a9c7c52df987854.package",
            "simmattically_legacybackgrounds_forgottenhollow_#e1abd0d4fbc4d069.package",
            "simmattically_legacybackgrounds_garden_#f2bd81485e071775.package",
            "simmattically_legacybackgrounds_glade_#3bac67480f283429.package",
            "simmattically_legacybackgrounds_granitefallsdawn_#a088afa4da6c39cc.package",
            "simmattically_legacybackgrounds_granitefallsday_#57576cc90f36fad8.package",
            "simmattically_legacybackgrounds_granitefallsmorning_#ebe0b2e5dbaaabd6.package",
            "simmattically_legacybackgrounds_gregsshack_#a87533d22abc7f6c.package",
            "simmattically_legacybackgrounds_hopewellhills_#6ed55639615597c4.package",
            "simmattically_legacybackgrounds_komorebilake_#9412be05c4d97f2d.package",
            "simmattically_legacybackgrounds_komorebitrain_#b5017693736bb7d2.package",
            "simmattically_legacybackgrounds_magicportal_#666afbc9c10ae945.package",
            "simmattically_legacybackgrounds_metro_#587d581717fa7045.package",
            "simmattically_legacybackgrounds_moonwoodexvacator_#b3289f07d2ce96f1.package",
            "simmattically_legacybackgrounds_night_#92f021ff46ac24f4.package",
            "simmattically_legacybackgrounds_nordhavenmermaid_#9ba0ce71f0e24738.package",
            "simmattically_legacybackgrounds_nordhavennight_#b69bd7547155dfd3.package",
            "simmattically_legacybackgrounds_nordhavenpark_#c0c47eb304002feb.package",
            "simmattically_legacybackgrounds_pathway_#a314ed0fd0646e68.package",
            "simmattically_legacybackgrounds_ravenwoodwell_#3198d50fc98280cb.package",
            "simmattically_legacybackgrounds_sageshoreline_#4e863993e32e412f.package",
            "simmattically_legacybackgrounds_seaarch_#bc70ee4c0f7125c7.package",
            "simmattically_legacybackgrounds_spicemarket_#13b06f173ba44f84.package",
            "simmattically_legacybackgrounds_sulani_#c0f081f9dadf25cc.package",
            "simmattically_legacybackgrounds_tartosabeach_#157549a1d7f78549.package",
            "simmattically_legacybackgrounds_tartosalighthouse_#6e3b688f27a57848.package",
            "simmattically_legacybackgrounds_tartosastreet_#26cee536d1d5d5a5.package",
            "simmattically_legacybackgrounds_tomarangbeach_#0ffc97df4caa0026.package",
            "simmattically_legacybackgrounds_willowcreekriver_#eeba2d7a7628f1a6.package",
            "simmattically_refreshedmainmenu3",
            "refreshedmainmenu3",
            "refreshed_main_menu_3",
            "refreshed-main-menu-3",
            "refreshed main menu 3",
            "simmattically_originalgamebackgrounds",
            "simmattically_legacybackgrounds",
        ],
        "name": "Refreshed Main Menu 3",
        "creator": "SimMattically",
        "mod_title": "Refreshed Main Menu 3",
        "override_mod_title": True,
        "version": "3.2.1",
        "requires_option_modal": True,
        "option_modal_prompt": "본체(BASE)는 필수 설치되며, 대체 로고 및 배경 팩(오리지널/레거시)은 원하는 항목만 선택해 함께 다운로드할 수 있습니다.",
        "option_presets": [
            {
                "file_name": "SimMattically_RefreshedMainMenu3_BASE.zip",
                "label": "Refreshed Main Menu 3 BASE 본체 (필수 · 2개 파일)",
                "description": "SimMattically_RefreshedMainMenu3_BASE.package + DefaultBackground.package",
                "match_tokens": ["simmattically_refreshedmainmenu3_base.package"],
            },
        ],
        "optional_addons": [
            {
                "file_name": "SimMattically_RefreshedMainMenu3_Optional_AlternativeLogo.package",
                "label": "Optional Alternative Logo (대체 로고 · 선택)",
            },
            {
                "file_name": "SimMattically_OriginalGameBackgroundsPack.zip",
                "label": "Original Game Backgrounds Pack (오리지널 게임 배경 4종 · 선택)",
                "member_prefixes": ["simmattically_originalgamebackgrounds_"],
            },
            {
                "file_name": "SimMattically_LegacyBackgroundsPack.zip",
                "label": "Legacy Backgrounds Pack (레거시 배경 37종 · 선택)",
                "member_prefixes": ["simmattically_legacybackgrounds_"],
            },
        ],
        "links": [
            ("Patreon (공식)", "Refreshed Main Menu 3 | SimMattically", "https://www.patreon.com/SimMattically/posts/refreshed-main-3-133777443"),
        ]
    },
    {
        "keywords": [
            "simmattically_refreshedmainmenu_optional_alternativelogo",
            "refreshedmainmenu_optional_alternativelogo",
        ],
        "name": "SimMattically_RefreshedMainMenu_Optional_AlternativeLogo",
        "creator": "SimMattically",
        "mod_title": "Refreshed Main Menu: Optional Alternative Logo",
        "version": "2025.05.06",
        "links": [
            ("Patreon (공식)", "Refreshed Main Menu: Homeview | SimMattically", "https://www.patreon.com/SimMattically/posts/refreshed-main-126640866")
        ]
    },
    {
        "keywords": [
            "simmattically_refreshedmainmenu_standalone_homeview.package",
            "simmattically_refreshedmainmenu_standalone_homeview",
            "refreshedmainmenu_standalone_homeview",
            "refreshed main menu: homeview",
            "refreshed main menu homeview",
        ],
        "name": "Refreshed Main Menu: Homeview",
        "creator": "SimMattically",
        "mod_title": "Refreshed Main Menu: Homeview",
        "version": "2025.05.06",
        "links": [
            ("Patreon (공식)", "Refreshed Main Menu: Homeview | SimMattically", "https://www.patreon.com/SimMattically/posts/refreshed-main-126640866")
        ]
    },
    {
        "keywords": [
            "nv_sm_motive_fail_energy_animation_replacement.package",
            "nv_sm_motive_fail_energy_animation_replacement",
            "motive_fail_energy_animation_replacement",
        ],
        "name": "NV_SM_Motive_Fail_Energy_Animation_Replacement",
        "creator": "NV Games",
        "mod_title": "Motive Fail Energy Animation Replacement",
        "version": "2025.03.14",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": [
            "nv_sm_asymcelebsocial_fan_faint_animation_replacement.package",
            "nv_sm_asymcelebsocial_fan_faint_animation_replacement",
            "asymcelebsocial_fan_faint_animation_replacement",
        ],
        "name": "NV_SM_AsymCelebSocial_Fan_Faint_Animation_Replacement",
        "creator": "NV Games",
        "mod_title": "AsymCelebSocial Fan Faint Animation Replacement",
        "version": "2025.03.14",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": [
            "nv_sm_werewolf_howling_animation_replacement.package",
            "nv_sm_werewolf_howling_animation_replacement",
            "werewolf_howling_animation_replacement",
        ],
        "name": "NV_SM_Werewolf_Howling_Animation_Replacement",
        "creator": "NV Games",
        "mod_title": "Werewolf Howling Animation Replacement",
        "version": "2025.03.14",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": [
            "nv_sm_no_overhead_effects.package",
            "nv_sm_no_overhead_effects",
            "no_overhead_effects",
        ],
        "name": "NV_SM_No_Overhead_Effects",
        "creator": "NV Games",
        "mod_title": "No Overhead Effects",
        "version": "2022.09.16",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": [
            "nv_sm_no_effects.package",
            "nv_sm_no_effects",
        ],
        "name": "NV_SM_No_Effects",
        "creator": "NV Games",
        "mod_title": "No Effects",
        "version": "2025.03.14",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": [
            "nv_sm_standing_idle_neutral.package",
            "nv_sm_standing_idle_neutral",
            "nv_sm_standing_idle.package",
            "nv_sm_standing_idle",
            "nv.sm standing idle",
            "nv. sm standing idle",
        ],
        "name": "NV_SM_Standing_Idle",
        "creator": "NV Games",
        "mod_title": "Standing Idle",
        "version": "2023.03.21",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": [
            "nv_sm_facialoverlay_animation_replacement_adult_all.package",
            "nv_sm_facialoverlay_animation_replacement_adult_angry.package",
            "nv_sm_facialoverlay_animation_replacement_adult_bored.package",
            "nv_sm_facialoverlay_animation_replacement_adult_confident.package",
            "nv_sm_facialoverlay_animation_replacement_adult_happy.package",
            "nv_sm_facialoverlay_animation_replacement_adult_sad.package",
            "nv_sm_facialoverlay_animation_replacement_children_all.package",
            "nv_sm_facialoverlay_animation_replacement_children_angry.package",
            "nv_sm_facialoverlay_animation_replacement_children_bored.package",
            "nv_sm_facialoverlay_animation_replacement_children_happy.package",
            "nv_sm_facialoverlay_animation_replacement_children_sad.package",
            "nv_sm_facialoverlay_animation_replacement",
            "facialoverlay_animation_replacement",
            "nv.sm facial overlay animation replacement",
            "nv. sm facial overlay animation replacement",
        ],
        "name": "NV_SM_FacialOverlay_Animation_Replacement",
        "creator": "NV Games",
        "mod_title": "Facial Overlay Animation Replacement",
        "version": "2025.03.15",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": ["nv_sm_ui_mood", "nv_sm_ui_mood_01_adult_all", "nv_sm_ui_mood_01_children_all"],
        "name": "NV_SM_UI_Mood",
        "creator": "NV Games",
        "mod_title": "",
        "version": "2025.03.15",
        "links": [
            ("Patreon (공식)", "SMALL MODS | NV . Games", "https://www.patreon.com/nv_games/posts/small-mods-69121597")
        ]
    },
    {
        "keywords": ["sims4me_lessfacialoveraction", "lessfacialoveraction", "less facial overaction"],
        "name": "Less Facial Overaction",
        "creator": "Bienchen (sims4me)",
        "mod_title": "Less Facial Overaction",
        "version": "2026.09.06",
        "links": [
            ("CurseForge (공식)", "Less Facial Overaction | Bienchen (sims4me)", "https://www.curseforge.com/sims4/mods/less-facial-overaction")
        ]
    },
    {
        "keywords": ["friedgil_random_name_korean_translation_compilation"],
        "name": "FriedGil_Random_Name_Korean_Translation_Compilation",
        "creator": "FriedGil",
        "mod_title": "Random Name Korean Translation Compilation",
        "version": "2026.02.05",
        "release_notes": "네이버 블로그 참고 (무료)",
        "links": [
            ("네이버 블로그 참고 (무료)", "FriedGil 랜덤 이름 한글화 배포 포스트", "https://blog.naver.com/friedg/221810746795")
        ]
    },
    {
        "keywords": ["friedgil_random_name_korean_translation_no_korean"],
        "name": "FriedGil_Random_Name_Korean_Translation_NO_Korean",
        "creator": "FriedGil",
        "mod_title": "Random Name Korean Translation (NO Korean)",
        "version": "2026.02.05",
        "release_notes": "네이버 블로그 참고 (무료)",
        "links": [
            ("네이버 블로그 참고 (무료)", "FriedGil 랜덤 이름 한글화 배포 포스트", "https://blog.naver.com/friedg/221810746795")
        ]
    },
    {
        "keywords": ["friedgil_random_name_korean_translation_no_cl&il", "friedgil_random_name_korean_translation_no_cl_il"],
        "name": "FriedGil_Random_Name_Korean_Translation_NO_CL&IL",
        "creator": "FriedGil",
        "mod_title": "Random Name Korean Translation (NO CL&IL)",
        "version": "2026.02.05",
        "release_notes": "네이버 블로그 참고 (무료)",
        "links": [
            ("네이버 블로그 참고 (무료)", "FriedGil 랜덤 이름 한글화 배포 포스트", "https://blog.naver.com/friedg/221810746795")
        ]
    },
    {
        "keywords": ["friedgil_random_name_korean_translation", "friedgil", "friedgil_random_name", "random_name_korean_translation"],
        "name": "FriedGil_Random_Name_Korean_Translation",
        "creator": "FriedGil",
        "mod_title": "Random Name Korean Translation",
        "version": "2026.02.05",
        "release_notes": "네이버 블로그 참고 (무료)",
        "links": [
            ("네이버 블로그 참고 (무료)", "FriedGil 랜덤 이름 한글화 배포 포스트", "https://blog.naver.com/friedg/221810746795")
        ]
    },
    {
        "keywords": ["tmex-betterexceptions", "betterexceptions", "better exceptions"],
        "name": "Better Exceptions",
        "creator": "TwistedMexi",
        "mod_title": "Better Exceptions",
        "version": "3.17",
        "links": [
            ("Patreon (공식)", "Better Exceptions v3.17 | TwistedMexi", "https://www.patreon.com/TwistedMexi/posts/better-v3-17-mod-130049745"),
            ("Patreon 채널", "TwistedMexi Official Patreon", "https://www.patreon.com/TwistedMexi"),
            ("CurseForge (공식)", "Better Exceptions | TwistedMexi", "https://www.curseforge.com/sims4/mods/better-exceptions")
        ]
    },
    {
        "keywords": [
            "tmex-betterbuildbuy.ts4script",
            "tmex-betterbuildbuy.package",
            "tmex-betterbuildbuy",
            "tmex_betterbuildbuy",
            "betterbuildbuy",
            "better_buildbuy",
            "better buildbuy",
            "better build buy",
            "better_build_buy",
        ],
        "name": "Better BuildBuy",
        "creator": "TwistedMexi",
        "mod_title": "Better BuildBuy",
        "version": "4.5",
        "links": [
            ("Patreon (공식)", "Better BuildBuy v4.5 | TwistedMexi", "https://www.patreon.com/TwistedMexi/posts/better-buildbuy-135871452"),
            ("Patreon 채널", "TwistedMexi Official Patreon", "https://www.patreon.com/TwistedMexi")
        ]
    },
    {
        "keywords": [
            "tmex-tool.ts4script",
            "tmex-tool.package",
            "tmex-t.o.o.l",
            "tmex-tool",
            "tmex_tool",
            "tmex tool",
            "t.o.o.l",
            "부밖사이",
            "takes objects off lot",
        ],
        "name": "T.O.O.L",
        "creator": "TwistedMexi",
        "mod_title": "T.O.O.L (부밖사이)",
        "override_mod_title": True,
        "version": "3.2",
        "links": [
            ("Patreon (공식)", "T.O.O.L v3.2 | TwistedMexi", "https://www.patreon.com/TwistedMexi/posts/tool-v3-2-patch-144306626"),
            ("CurseForge (공식)", "T.O.O.L | TwistedMexi", "https://www.curseforge.com/sims4/mods/t-o-o-l"),
        ]
    },
    {
        "keywords": [
            "tmex-allscenarios.ts4script",
            "tmex-allscenarios.package",
            "tmex-allscenarios",
            "tmex_allscenarios",
            "allscenarios",
            "all scenarios",
        ],
        "name": "All Scenarios",
        "creator": "TwistedMexi",
        "mod_title": "All Scenarios",
        "version": "",
        "links": [
            ("Patreon (공식)", "All Scenarios | TwistedMexi", "https://www.patreon.com/TwistedMexi/posts/all-scenarios-v3-127164163")
        ]
    },
    {
        "keywords": ["walkingbounce.package", "walkingbounce", "walking bounce", "walking bounces", "bouncing sims 4"],
        "name": "Walking Bounce",
        "creator": "Bouncing Sims 4",
        "mod_title": "Walking Bounce",
        "override_mod_title": True,
        "version": "2026.11.10",
        "is_paid": True,
        "release_notes": "선배포 버전이어서 자동 다운로드가 불가능합니다. (Patreon 공식 링크)",
        "links": [
            ("Patreon (선배포)", "Bouncing Sims 4 | WalkingBounce", "https://www.patreon.com/TonicSims/posts/bouncing-sims-4-174891794")
        ]
    },
    {
        "keywords": [
            "sulsul_ai_mod",
            "sulsul ai mod",
            "sulsul_ai",
            "mod sulsul ai",
        ],
        "name": "SulSul AI Mod",
        "creator": "sulsul",
        "mod_title": "SulSul AI Mod",
        "override_mod_title": True,
        "version": "",
        "is_unreleased": True,
        "release_notes": "미출시 상태 모드로 업데이트 대상에서 제외됩니다.",
        "links": [],
    },
    {
        "keywords": [
            "pandasama_dramageneratorscript.ts4script",
            "pandasama_dramageneratorscript",
            "pandasama_dramagenerator_core",
            "pandasama_dramagenerator_abandonedbaby_module",
            "pandasama_dramagenerator_runawaychild_module",
            "pandasama_dramagenerator",
            "drama_generator",
            "dramagenerator",
            "drama generator",
        ],
        "name": "Drama Generator",
        "creator": "Pandasama",
        "mod_title": "Drama Generator",
        "version": "1.23",
        "links": [
            ("Pandasama Official (공식)", "Drama Generator Mod | Pandasama", "https://www.pandasama.com/drama-generator-mod/#downloads")
        ]
    },
    {
        "keywords": [
            "pandasama_childbirth.ts4script",
            "pandasama_childbirth_mod",
            "pandasama_childbirth",
            "childbirth_mod",
            "child_birth_mod",
            "child birth mod",
            "child birth",
            "childbirth",
        ],
        "name": "Child Birth",
        "creator": "Pandasama",
        "mod_title": "Child Birth",
        "version": "1.983",
        "links": [
            ("Pandasama Official (공식)", "Child Birth Mod | Pandasama", "https://www.pandasama.com/child-birth-mod/#downloads")
        ]
    },
    {
        "keywords": [
            "divine ascension trailer - lot&sims.zip",
            "divine ascension trailer - lot&sims",
            "divine_ascension_trailer_lot&sims",
            "divine ascension trailer",
            "lot&sims",
        ],
        "name": "Divine Ascension Trailer - Lot&Sims",
        "creator": "SpinningPlumbobs",
        "mod_title": "Divine Ascension Trailer - Lot&Sims",
        "version": "2026.07.21",
        "links": [
            ("Patreon (공식)", "Divine Ascension Mod (Lot & Sims) | SpinningPlumbobs", "https://www.patreon.com/spinningplumbobs/posts/divine-ascension-152466612")
        ]
    },
    {
        "keywords": [
            "spinningplumbobs_divineascension",
            "spinningplumbobs_divinemod.ts4script",
            "spinningplumbobs_divinemod",
            "spinningplumbobs_divineascension_main.package",
            "spinningplumbobs_divineascension_main",
            "sp_divineascension_stbls.package",
            "sp_divineascension_stbls",
            "sp_da_animations",
            "divine ascension mod",
            "divine_ascension",
            "divineascension",
        ],
        "name": "Divine Ascension Mod",
        "creator": "SpinningPlumbobs",
        "mod_title": "Divine Ascension Mod",
        "version": "2026.07.21",
        "links": [
            ("Patreon (공식)", "Divine Ascension Mod | SpinningPlumbobs", "https://www.patreon.com/spinningplumbobs/posts/divine-ascension-152466612")
        ]
    },
    {
        "keywords": ["_kor_juicetodrink.package", "_kor_juicetodrink", "kor_juicetodrink", "(kor)juicetodrink", "juicetodrink"],
        "name": "_KOR_JuicetoDrink",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 애드온 (_KOR_JuicetoDrink)",
        "version": "2024.03.17",
        "release_notes": "바람별 통합한글화모음 애드온 (Postype 무료 공개)",
        "links": [
            ("Postype (무료)", "통합한글화모음 애드온 | 바람별", "https://www.postype.com/@wwwindystar/post/10314790"),
            ("Patreon (무료)", "통합한글화모음 애드온 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-53821570")
        ]
    },
    {
        "keywords": ["_kor_beerbrewing.package", "_kor_beerbrewing", "kor_beerbrewing", "(kor)beerbrewing", "beerbrewing"],
        "name": "_KOR_BeerBrewing",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 애드온 (_KOR_BeerBrewing)",
        "version": "2024.03.17",
        "release_notes": "바람별 통합한글화모음 애드온 (Postype 무료 공개)",
        "links": [
            ("Postype (무료)", "통합한글화모음 애드온 | 바람별", "https://www.postype.com/@wwwindystar/post/10314790"),
            ("Patreon (무료)", "통합한글화모음 애드온 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-53821570")
        ]
    },
    {
        "keywords": ["_kor_plasmatoblood.package", "_kor_plasmatoblood", "kor_plasmatoblood", "(kor)plasmatoblood", "plasmatoblood"],
        "name": "_KOR_PlasmaToBlood",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 애드온 (_KOR_PlasmaToBlood)",
        "version": "2024.03.17",
        "release_notes": "바람별 통합한글화모음 애드온 (Postype 무료 공개)",
        "links": [
            ("Postype (무료)", "통합한글화모음 애드온 | 바람별", "https://www.postype.com/@wwwindystar/post/10314790"),
            ("Patreon (무료)", "통합한글화모음 애드온 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-53821570")
        ]
    },
    {
        "keywords": ["_kor_bloodbeer.package", "_kor_bloodbeer", "kor_bloodbeer", "(kor)bloodbeer", "bloodbeer"],
        "name": "_KOR_BloodBeer",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 애드온 (_KOR_BloodBeer)",
        "version": "2024.03.17",
        "release_notes": "바람별 통합한글화모음 애드온 (Postype 무료 공개)",
        "links": [
            ("Postype (무료)", "통합한글화모음 애드온 | 바람별", "https://www.postype.com/@wwwindystar/post/10314790"),
            ("Patreon (무료)", "통합한글화모음 애드온 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-53821570")
        ]
    },
    {
        "keywords": ["automaticpreferences.package", "automaticpreferences", "automatic_preferences"],
        "name": "AutomaticPreferences",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 애드온 (AutomaticPreferences)",
        "version": "2024.03.17",
        "release_notes": "바람별 통합한글화모음 애드온 (Postype 무료 공개)",
        "links": [
            ("Postype (무료)", "통합한글화모음 애드온 | 바람별", "https://www.postype.com/@wwwindystar/post/10314790"),
            ("Patreon (무료)", "통합한글화모음 애드온 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-53821570")
        ]
    },
    {
        "keywords": [
            "wlpo-livedrag.zip",
            "wlpo-livedrag",
            "wlpo_livedragall.package",
            "wlpo_livedragall",
            "wlpo_livedrag",
            "livedrag.zip",
            "livedragall.package",
            "livedragall",
            "livedrag",
            "생활 구매 향상 모드 애드온",
        ],
        "name": "생활 구매 향상 모드 애드온",
        "creator": "바람별",
        "mod_title": "생활 구매 향상 모드 애드온",
        "override_mod_title": True,
        "version": "V13.1",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 생활 구매 향상 모드 애드온 버전을 선택해 주세요. (분리버전 LiveDrag.zip / 통합버전 LiveDragAll.package 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "WLPO-LiveDrag.zip",
                "label": "LiveDrag.zip (분리버전 · 택1)",
                "match_tokens": ["wlpo-livedrag", "livedrag.zip", "livedrag"],
            },
            {
                "file_name": "WLPO_LiveDragAll.package",
                "label": "LiveDragAll.package (통합버전 · 택1)",
                "match_tokens": ["livedragall"],
            },
        ],
        "links": [
            ("네이버 블로그 (무료)", "V13.1 생활 구매 향상 모드 | 바람별", "https://blog.naver.com/wwwindystar/222803448393")
        ]
    },
    {
        "keywords": [
            "wlpo.package",
            "wlpo-nocc.package",
            "wlpo_nocc.package",
            "wlpo-all.package",
            "wlpo_all.package",
            "wlpo_nocc",
            "wlpo-nocc",
            "wlpo-all",
            "wlpo_all",
            "wlpo",
            "생활 구매 향상 모드",
            "222803448393",
        ],
        "name": "생활 구매 향상 모드",
        "creator": "바람별",
        "mod_title": "생활 구매 향상 모드",
        "override_mod_title": True,
        "version": "V13.1",
        "requires_option_modal": True,
        "option_modal_prompt": "설치할 생활 구매 향상 모드 코어 버전을 선택해 주세요. (WLPO 기본 / WLPO_NOCC 태그 미수정 / WLPO-ALL 통합 중 1개 선택 · 동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "WLPO.package",
                "label": "WLPO (기본 · 택1)",
                "match_tokens": ["wlpo.package"],
            },
            {
                "file_name": "WLPO-NOCC.package",
                "label": "WLPO_NOCC (태그 미수정 · 택1)",
                "match_tokens": ["wlpo-nocc", "wlpo_nocc"],
            },
            {
                "file_name": "WLPO-ALL.package",
                "label": "WLPO-ALL (전체 통합 · 택1)",
                "match_tokens": ["wlpo-all", "wlpo_all"],
            },
        ],
        "links": [
            ("네이버 블로그 (무료)", "V13.1 생활 구매 향상 모드 | 바람별", "https://blog.naver.com/wwwindystar/222803448393")
        ]
    },
    {
        "keywords": [
            "sorter.package",
            "sorter.ts4script",
            "sorterv21.1",
            "sorterv21",
            "sorterv20",
            "sorterv19",
            "sorterv",
            "파이 메뉴 정렬 모드",
            "파이메뉴 정렬 모드",
            "222905723480",
        ],
        "name": "파이 메뉴 정렬 모드",
        "creator": "바람별",
        "mod_title": "파이 메뉴 정렬 모드",
        "override_mod_title": True,
        "version": "21.3",
        "links": [
            ("네이버 블로그 (무료)", "V21.3 파이 메뉴 정렬 모드 | 바람별", "https://blog.naver.com/wwwindystar/222905723480")
        ]
    },
    {
        "keywords": [
            "personalityturnons.package",
            "personalityturnons",
            "호불호 수정 모드",
            "호불호 수정",
        ],
        "name": "호불호 수정 모드",
        "creator": "바람별",
        "mod_title": "호불호 수정 모드",
        "override_mod_title": True,
        "version": "2026.06.05",
        "links": [
            ("네이버 블로그 (무료)", "호불호 수정 모드 (2026.06.05) | 바람별", "https://blog.naver.com/wwwindystar/222905723480")
        ]
    },
    {
        "keywords": ["wamtik-v99p2-ff"],
        "name": "_WAMTIK-V99P2-FF",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 순결버전 (성씨-이름 FF)",
        "version": "V99P2",
        "is_early_access": True,
        "links": [
            ("Postype (후원자 전용)", "통합한글화모음 V99P2 순결버전 | 바람별", "https://www.postype.com/@wwwindystar/post/9789832"),
        ],
    },
    {
        "keywords": ["wamtik-v99p2", "한글화 모드 순결버전", "한글화 모드 순한맛", "한글화 모드 정식버전 순한맛"],
        "name": "_WAMTIK-V99P2",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 순결버전",
        "version": "V99P2",
        "is_early_access": True,
        "links": [
            ("Postype (후원자 전용)", "통합한글화모음 V99P2 순결버전 | 바람별", "https://www.postype.com/@wwwindystar/post/9789832"),
        ],
    },
    {
        "keywords": ["_wamtik-v99p1-ff", "!wamtik-v99p1-ff", "wamtik-v99p1-ff", "_wamtik-v98-alpha-ff", "!wamtik-v98-alpha-ff", "wamtik-v98-alpha-ff", "_wamtik-v98p8-ff", "!wamtik-v98p8-ff", "wamtik-v98p8-ff"],
        "name": "_WAMTIK-V99P1-FF",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 순결버전 (성씨-이름 FF)",
        "version": "V99P1",
        "is_early_access": True,
        "release_notes": "바람별 한글화 모드 순결버전 · 풀네임 성씨-이름(FF) 표시 버전 (후원자 전용 · 수동 다운로드 안내)",
        "links": [
            ("Postype", "통합한글화모음 V99P1 순결버전 (Postype)", "https://www.postype.com/@wwwindystar/post/9789832"),
            ("Patreon (후원자 전용)", "바람별 ZIMS 통합 한글화 (Patreon)", "https://www.patreon.com/cw/wwindystarZIMS"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": ["_wamtik-v99p1", "!wamtik-v99p1", "wamtik-v99p1", "_wamtik-v98-alpha", "!wamtik-v98-alpha", "wamtik-v98-alpha", "_wamtik-v98p8", "!wamtik-v98p8", "wamtik-v98p8"],
        "name": "_WAMTIK-V99P1",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 순결버전",
        "version": "V99P1",
        "is_early_access": True,
        "release_notes": "바람별 한글화 모드 순결버전 · 기본 이름 표시 버전 (후원자 전용 · 수동 다운로드 안내)",
        "links": [
            ("Postype", "통합한글화모음 V99P1 순결버전 (Postype)", "https://www.postype.com/@wwwindystar/post/9789832"),
            ("Patreon (후원자 전용)", "바람별 ZIMS 통합 한글화 (Patreon)", "https://www.patreon.com/cw/wwindystarZIMS"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": ["wamtik-v99b2-ff"],
        "name": "!WAMTIK-V99B2-FF",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 베타버전 빨간맛 (성씨-이름 FF)",
        "version": "V99B2",
        "is_early_access": True,
        "links": [
            ("Patreon (후원자 전용)", "통합한글화모음 V99B2 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-69805432"),
        ],
    },
    {
        "keywords": ["wamtik-v99b2", "한글화 모드 베타버전 빨간맛"],
        "name": "!WAMTIK-V99B2",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 베타버전 빨간맛",
        "version": "V99B2",
        "is_early_access": True,
        "links": [
            ("Patreon (후원자 전용)", "통합한글화모음 V99B2 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-69805432"),
        ],
    },
    {
        "keywords": ["!wamtik-v99b1-ff", "_wamtik-v99b1-ff", "wamtik-v99b1-ff", "!wamtik-v98r-alpha-ff", "_wamtik-v98r-alpha-ff", "wamtik-v98r-alpha-ff", "!wamtik-v98b8-ff", "_wamtik-v98b8-ff", "wamtik-v98b8-ff"],
        "name": "!WAMTIK-V99B1-FF",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 베타버전 빨간맛 (성씨-이름 FF)",
        "version": "V99B1",
        "is_early_access": True,
        "release_notes": "베타버전 빨간맛 · 풀네임 성씨-이름(FF) 표시 버전 (후원자 전용 · 수동 다운로드 안내)",
        "links": [
            ("Patreon (후원자 전용)", "통합한글화모음 V99B1 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-69805432"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": ["!wamtik-v99b1", "_wamtik-v99b1", "wamtik-v99b1", "!wamtik-v98r-alpha", "_wamtik-v98r-alpha", "wamtik-v98r-alpha", "!wamtik-v98b8", "_wamtik-v98b8", "wamtik-v98b8"],
        "name": "!WAMTIK-V99B1",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 베타버전 빨간맛",
        "version": "V99B1",
        "is_early_access": True,
        "release_notes": "베타버전 빨간맛 · 기본 이름 표시 버전 (후원자 전용 · 수동 다운로드 안내)",
        "links": [
            ("Patreon (후원자 전용)", "통합한글화모음 V99B1 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-69805432"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": ["!wamtik-v98rb-ff", "_wamtik-v98rb-ff", "wamtik-v98rb-ff", "!wamtik-v97.9r-ff", "_wamtik-v97.9r-ff", "wamtik-v97.9r-ff", "!wamtik-v97.8r-ff", "_wamtik-v97.8r-ff", "wamtik-v97.8r-ff"],
        "name": "!WAMTIK-V98Rb-FF",
        "creator": "바람별",
        "mod_title": "바람별 공식 한글화 모드 빨간맛 (성씨-이름 FF)",
        "version": "V98Rb",
        "release_notes": "바람별 공식 한글화 모드 공개버전 빨간맛 · 풀네임 성씨-이름(FF) 표시 버전 (Patreon 무료 공개)",
        "links": [
            ("Patreon (공식)", "통합한글화모음 V98Rb | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-58263282"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": ["!wamtik-v98rb", "_wamtik-v98rb", "wamtik-v98rb", "!wamtik-v97.9r", "_wamtik-v97.9r", "wamtik-v97.9r", "!wamtik-v97.8r", "_wamtik-v97.8r", "wamtik-v97.8r", "한글화 모드 정식버전 빨간맛"],
        "name": "!WAMTIK-V98Rb",
        "creator": "바람별",
        "mod_title": "바람별 공식 한글화 모드 빨간맛",
        "version": "V98Rb",
        "release_notes": "바람별 공식 한글화 모드 공개버전 빨간맛 · 기본 이름 표시 버전 (Patreon 무료 공개)",
        "links": [
            ("Patreon (공식)", "통합한글화모음 V98Rb | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-58263282"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": ["wamtik-v98b-ff"],
        "name": "!WAMTIK-V98b-FF",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 정식버전 (성씨-이름 FF)",
        "version": "V98b",
        "links": [
            ("네이버 블로그 (무료)", "한글화 모드 정식버전 V98b | 바람별", "https://blog.naver.com/wwwindystar/220460594769"),
        ],
    },
    {
        "keywords": ["wamtik-v98b", "한글화 모드 정식버전"],
        "name": "!WAMTIK-V98b",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 정식버전",
        "version": "V98b",
        "links": [
            ("네이버 블로그 (무료)", "한글화 모드 정식버전 V98b | 바람별", "https://blog.naver.com/wwwindystar/220460594769"),
        ],
    },
    {
        "keywords": ["!wamtik-v98a-ff", "_wamtik-v98a-ff", "wamtik-v98a-ff", "!wamtik-v97.9-ff", "_wamtik-v97.9-ff", "wamtik-v97.9-ff", "!wamtik-v97.8-ff", "_wamtik-v97.8-ff", "wamtik-v97.8-ff"],
        "name": "!WAMTIK-V98a-FF",
        "creator": "바람별",
        "mod_title": "바람별 공식 한글화 모드 (성씨-이름 FF)",
        "version": "V98a",
        "release_notes": "바람별 공식 한글화 모드 · 풀네임 성씨-이름(FF) 표시 버전 (네이버 블로그 무료 공개)",
        "links": [
            ("네이버 블로그 참고 (무료)", "바람별 심즈 4 공식 한글화 모드", "https://blog.naver.com/wwwindystar/220460594769"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("Patreon (선배포)", "바람별 ZIMS 통합 한글화 (Patreon)", "https://www.patreon.com/cw/wwindystarZIMS")
        ]
    },
    {
        "keywords": ["!wamtik-v98a", "_wamtik-v98a", "wamtik-v98a", "!wamtik-v97.9", "_wamtik-v97.9", "wamtik-v97.9", "!wamtik-v97.8", "_wamtik-v97.8", "wamtik-v97.8"],
        "name": "!WAMTIK-V98a",
        "creator": "바람별",
        "mod_title": "바람별 공식 한글화 모드",
        "version": "V98a",
        "release_notes": "바람별 공식 한글화 모드 · 기본 이름 표시 버전 (네이버 블로그 무료 공개)",
        "links": [
            ("네이버 블로그 참고 (무료)", "바람별 심즈 4 공식 한글화 모드", "https://blog.naver.com/wwwindystar/220460594769"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("Patreon (선배포)", "바람별 ZIMS 통합 한글화 (Patreon)", "https://www.patreon.com/cw/wwindystarZIMS")
        ]
    },
    {
        "keywords": ["wamtik-v99g2-ff"],
        "name": "!WAMTIK-V99G2-FF",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 선배포 버전 (성씨-이름 FF)",
        "version": "V99G2",
        "is_early_access": True,
        "links": [
            ("Patreon (선배포)", "통합한글화모음 V99G2 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-6934708"),
        ],
    },
    {
        "keywords": ["wamtik-v99g2", "한글화 모드 선배포 버전"],
        "name": "!WAMTIK-V99G2",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 선배포 버전",
        "version": "V99G2",
        "is_early_access": True,
        "links": [
            ("Patreon (선배포)", "통합한글화모음 V99G2 | 바람별 ZIMS", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-6934708"),
        ],
    },
    {
        "keywords": ["!wamtik-v99g1-ff", "_wamtik-v99g1-ff", "wamtik-v99g1-ff", "!wamtik-v99g0a-ff", "_wamtik-v99g0a-ff", "wamtik-v99g0a-ff", "!wamtik-v98g10-ff", "_wamtik-v98g10-ff", "wamtik-v98g10-ff", "!wamtik-v98g8-ff", "_wamtik-v98g8-ff", "wamtik-v98g8-ff"],
        "name": "!WAMTIK-V99G1-FF",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드 (성씨-이름 FF)",
        "version": "V99G1",
        "is_early_access": True,
        "release_notes": "선배포모드 번역이 추가되는 광역후원자 버전 · 풀네임 성씨-이름(FF) 표시 (수동 다운로드 안내)",
        "links": [
            ("Patreon (선배포)", "바람별 ZIMS 통합 한글화 (Patreon)", "https://www.patreon.com/cw/wwindystarZIMS"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": ["!wamtik-v99g1", "_wamtik-v99g1", "wamtik-v99g1", "!wamtik-v99g0a", "_wamtik-v99g0a", "wamtik-v99g0a", "!wamtik-v98g10", "_wamtik-v98g10", "wamtik-v98g10", "!wamtik-v98g8", "_wamtik-v98g8", "wamtik-v98g8", "wamtik", "바람별", "바람별한글화"],
        "name": "!WAMTIK-V99G1",
        "creator": "바람별",
        "mod_title": "바람별 한글화 모드",
        "version": "V99G1",
        "is_early_access": True,
        "release_notes": "선배포모드 번역이 추가되는 광역후원자 버전 (수동 다운로드 안내)",
        "links": [
            ("Patreon (선배포)", "바람별 ZIMS 통합 한글화 (Patreon)", "https://www.patreon.com/cw/wwindystarZIMS"),
            ("Postype", "바람별의 포스타입 (Postype)", "https://www.postype.com/@wwwindystar"),
            ("네이버 블로그", "바람별의 심즈 4 네이버 블로그", "https://blog.naver.com/wwwindystar")
        ]
    },
    {
        "keywords": [
            "claudiasharon_grabicecreamfridge.package",
            "claudiasharon_garnishandtop_fridge_icecream-optional.package",
            "claudiasharon_grabicecreamfromfridge.zip",
            "grabicecreamfridge",
            "grabicecreamfromfridge",
            "grab ice cream from fridge",
            "grab_ice_cream_from_fridge",
            "garnishandtop_fridge_icecream",
        ],
        "name": "Grab Ice Cream From Fridge",
        "creator": "ClaudiaSharon",
        "mod_title": "Grab Ice Cream From Fridge",
        "override_mod_title": True,
        "version": "2024.07.12",
        "requires_option_modal": True,
        "option_modal_prompt": "본체 모드는 필수 설치되며, 아래 세부 옵션 파일(Garnish & Top)은 원하는 경우 선택해 함께 설치할 수 있습니다.",
        "option_presets": [
            {
                "file_name": "ClaudiaSharon_GrabIceCreamFridge.package",
                "label": "Grab Ice Cream From Fridge 본체 (필수)",
                "description": "ClaudiaSharon_GrabIceCreamFridge.package",
            },
        ],
        "optional_addons": [
            {
                "file_name": "ClaudiaSharon_GarnishAndTop_Fridge_IceCream-OPTIONAL.package",
                "label": "Garnish & Top Fridge Ice Cream (선택)",
            },
        ],
        "links": [
            ("Patreon (공식)", "Grab Ice Cream From Fridge | ClaudiaSharon", "https://www.patreon.com/ClaudiaSharon/posts/grab-ice-cream-69511617"),
            ("Patreon 채널", "ClaudiaSharon Official Patreon", "https://www.patreon.com/ClaudiaSharon"),
        ],
    },
    {
        "keywords": [
            "disl_rsm_interactintightspaces.package",
            "disl_rsm_interactintightspaces",
            "interactintightspaces",
            "interact in tight spaces",
            "interact_in_tight_spaces",
        ],
        "name": "Interact in Tight Spaces",
        "creator": "Down-In-Simsland",
        "mod_title": "Interact in Tight Spaces",
        "override_mod_title": True,
        "version": "2026.09.30",
        "links": [
            ("SimFileShare", "DISL_RSM_InteractInTightSpaces | Down-In-Simsland", "https://www.simfileshare.net/download/5171006/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_photography_instantphotophone.package",
            "disl_rsm_photography_overridezoomsize.ts4script",
            "disl_rsm_photography.zip",
            "disl_rsm_photography",
            "photography improvements",
            "photography_improvements",
        ],
        "name": "Photography Improvements",
        "creator": "Down-In-Simsland",
        "mod_title": "Photography Improvements",
        "override_mod_title": True,
        "version": "2025.02.26",
        "links": [
            ("SimFileShare", "DISL_RSM_Photography | Down-In-Simsland", "https://www.simfileshare.net/download/5177087/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_backgroundscupidcorner.package",
            "disl_rsm_backgroundscupidcorner",
            "backgroundscupidcorner",
            "background replacements for cupid corner",
            "background_replacements_for_cupid_corner",
        ],
        "name": "Background Replacements for Cupid Corner",
        "creator": "Down-In-Simsland",
        "mod_title": "Background Replacements for Cupid Corner",
        "override_mod_title": True,
        "version": "2025.02.26",
        "links": [
            ("SimFileShare", "DISL_RSM_BackgroundsCupidCorner | Down-In-Simsland", "https://www.simfileshare.net/download/4894564/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_shorterteens.package",
            "disl_rsm_shorterteens.ts4script",
            "disl_rsm_shorterteens.zip",
            "disl_rsm_shorterteens",
            "shorter teens",
            "shorter_teens",
        ],
        "name": "Shorter Teens",
        "creator": "Down-In-Simsland",
        "mod_title": "Shorter Teens",
        "override_mod_title": True,
        "version": "2025.02.26",
        "links": [
            ("SimFileShare", "DISL_RSM_ShorterTeens | Down-In-Simsland", "https://www.simfileshare.net/download/5174570/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_functionallovestruckweights.package",
            "disl_rsm_functionallovestruckweights",
            "functionallovestruckweights",
            "functional lovestruck weights",
            "functional_lovestruck_weights",
        ],
        "name": "Functional Lovestruck Weights",
        "creator": "Down-In-Simsland",
        "mod_title": "Functional Lovestruck Weights",
        "override_mod_title": True,
        "version": "2026.04.06",
        "links": [
            ("SimFileShare", "DISL_RSM_FunctionalLoveStruckWeights | Down-In-Simsland", "https://www.simfileshare.net/download/5952043/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_multifunctionalobjects_towels.package",
            "disl_rsm_multifunctionalobjects_towels",
            "multifunctionalobjects_towels",
            "multifunctional objects - towels",
            "multifunctional_objects_towels",
        ],
        "name": "Multifunctional Objects - Towels",
        "creator": "Down-In-Simsland",
        "mod_title": "Multifunctional Objects - Towels",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_RSM_MultifunctionalObjects_Towels | Down-In-Simsland", "https://www.simfileshare.net/download/5284463/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_multifunctionalobjects_gametable.package",
            "disl_rsm_multifunctionalobjects_gametable",
            "multifunctionalobjects_gametable",
            "multifunctional objects - game tables",
            "multifunctional_objects_game_tables",
        ],
        "name": "Multifunctional Objects - Game Tables",
        "creator": "Down-In-Simsland",
        "mod_title": "Multifunctional Objects - Game Tables",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_RSM_MultifunctionalObjects_GameTable | Down-In-Simsland", "https://www.simfileshare.net/download/5284465/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_multifunctionalobjects_podiums.package",
            "disl_rsm_multifunctionalobjects_podiums",
            "multifunctionalobjects_podiums",
            "multifunctional objects - podiums",
            "multifunctional_objects_podiums",
        ],
        "name": "Multifunctional Objects - Podiums",
        "creator": "Down-In-Simsland",
        "mod_title": "Multifunctional Objects - Podiums",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_RSM_MultifunctionalObjects_Podiums | Down-In-Simsland", "https://www.simfileshare.net/download/5284462/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_multifunctionalobjects_carvingcandlewoodwork.package",
            "disl_rsm_multifunctionalobjects_carvingcandlewoodwork",
            "multifunctionalobjects_carvingcandlewoodwork",
            "carvingcandlewoodwork",
            "multifunctional objects - woodworking",
            "multifunctional_objects_woodworking",
        ],
        "name": "Multifunctional Objects - Woodworking",
        "creator": "Down-In-Simsland",
        "mod_title": "Multifunctional Objects - Woodworking",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_RSM_MultifunctionalObjects_CarvingCandleWoodwork | Down-In-Simsland", "https://www.simfileshare.net/download/5323564/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_moreromantichugs.package",
            "disl_rsm_moreromantichugs",
            "moreromantichugs",
            "new romantic hugs",
            "new_romantic_hugs",
        ],
        "name": "New Romantic Hugs",
        "creator": "Down-In-Simsland",
        "mod_title": "New Romantic Hugs",
        "override_mod_title": True,
        "version": "2026.07.27",
        "links": [
            ("SimFileShare", "DISL_RSM_MoreRomanticHugs | Down-In-Simsland", "https://www.simfileshare.net/download/5317556/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_lessannoyances.package",
            "disl_rsm_lessannoyances",
            "lessannoyances",
            "less annoyances",
            "less_annoyances",
        ],
        "name": "Less Annoyances",
        "creator": "Down-In-Simsland",
        "mod_title": "Less Annoyances",
        "override_mod_title": True,
        "version": "2026.09.30",
        "links": [
            ("SimFileShare", "DISL_RSM_LessAnnoyances | Down-In-Simsland", "https://www.simfileshare.net/download/5404931/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_reducedpushupsitup.package",
            "disl_rsm_reducedpushupsitup",
            "reducedpushupsitup",
            "reduced sit-up and push-ups",
            "reduced_sit_up_and_push_ups",
        ],
        "name": "Reduced Sit-up and Push-ups",
        "creator": "Down-In-Simsland",
        "mod_title": "Reduced Sit-up and Push-ups",
        "override_mod_title": True,
        "version": "2026.09.30",
        "links": [
            ("SimFileShare", "DISL_RSM_ReducedPushUpSitUp | Down-In-Simsland", "https://www.simfileshare.net/download/5284459/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_moresalestableobjects.package",
            "disl_rsm_moresalestableobjects",
            "moresalestableobjects",
            "more options for sales tables",
            "more_options_for_sales_tables",
        ],
        "name": "More options for Sales Tables",
        "creator": "Down-In-Simsland",
        "mod_title": "More options for Sales Tables",
        "override_mod_title": True,
        "version": "2026.07.27",
        "links": [
            ("SimFileShare", "DISL_RSM_MoreSalesTableObjects | Down-In-Simsland", "https://www.simfileshare.net/download/6208838/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_moreoptionsbubbleespressocounters.package",
            "disl_rsm_moreoptionsbubbleespressocounters",
            "moreoptionsbubbleespressocounters",
            "more options for the bubble tea & espresso bar counters",
            "more_options_for_the_bubble_tea_espresso_bar_counters",
        ],
        "name": "More options for the Bubble Tea & Espresso Bar counters",
        "creator": "Down-In-Simsland",
        "mod_title": "More options for the Bubble Tea & Espresso Bar counters",
        "override_mod_title": True,
        "version": "2026.02.14",
        "links": [
            ("SimFileShare", "DISL_RSM_MoreOptionsBubbleEspressoCounters | Down-In-Simsland", "https://www.simfileshare.net/download/4856741/")
        ]
    },
    {
        "keywords": [
            "disl_rsm_simssessionsstageusable.package",
            "disl_rsm_simssessionsstageusable",
            "simssessionsstageusable",
            "sims sessions stage made usable",
            "sims_sessions_stage_made_usable",
        ],
        "name": "Sims Sessions Stage made usable",
        "creator": "Down-In-Simsland",
        "mod_title": "Sims Sessions Stage made usable",
        "override_mod_title": True,
        "version": "2025.02.26",
        "links": [
            ("SimFileShare", "DISL_RSM_SimsSessionsStageUsable | Down-In-Simsland", "https://www.simfileshare.net/download/4388130/")
        ]
    },
    {
        "keywords": [
            "falsehope_iloveyou.package",
            "falsehope_iloveyou",
            "yourfalsehope_iloveyou",
            "falsehope i love you",
            "yourfalsehope i love you",
        ],
        "name": "I Love You",
        "creator": "YourFalseHope",
        "mod_title": "I Love You",
        "override_mod_title": True,
        "version": "2024.11.18",
        "links": [
            ("Patreon (공식)", "I Love You | YourFalseHope", "https://www.patreon.com/YourFalseHope/posts/i-love-you-116206213"),
            ("Patreon 채널", "YourFalseHope Official Patreon", "https://www.patreon.com/YourFalseHope"),
        ],
    },
    {
        "keywords": [
            "littlemssam_canicomeover.package",
            "littlemssam_canicomeover.zip",
            "littlemssam_canicomeover",
            "canicomeover",
            "can i come over",
            "can_i_come_over",
        ],
        "name": "Can I Come Over",
        "creator": "LittleMsSam",
        "mod_title": "Can I Come Over",
        "override_mod_title": True,
        "version": "2024.12.28",
        "links": [
            ("CurseForge (공식)", "Can I Come Over | LittleMsSam", "https://www.curseforge.com/sims4/mods/can-i-come-over")
        ]
    },
    {
        "keywords": [
            "littlemssam_rsm_ep_il_toddlerplayinoceanwithseashell.package",
            "littlemssam_rsm_ep_il_toddlerplayinoceanwithseashell.zip",
            "littlemssam_rsm_ep_il_toddlerplayinoceanwithseashell",
            "toddlerplayinoceanwithseashell",
            "toddler play in ocean with seashell",
            "toddler_play_in_ocean_with_seashell",
        ],
        "name": "Toddler Play in Ocean with SeaShell",
        "creator": "LittleMsSam",
        "mod_title": "Toddler Play in Ocean with SeaShell",
        "override_mod_title": True,
        "version": "2023.03.23",
        "links": [
            ("CurseForge (공식)", "Toddler Play in Ocean with SeaShell | LittleMsSam", "https://www.curseforge.com/sims4/mods/rsm-island-living-toddler-play-in-ocean-with")
        ]
    },
    {
        "keywords": [
            "littlemssam_moreumbrellavariationsinworld.package",
            "littlemssam_moreumbrellavariationsinworld.zip",
            "littlemssam_moreumbrellavariationsinworld",
            "moreumbrellavariationsinworld",
            "more umbrella variations in world",
            "more_umbrella_variations_in_world",
        ],
        "name": "More Umbrella Variations in World",
        "creator": "LittleMsSam",
        "mod_title": "More Umbrella Variations in World",
        "override_mod_title": True,
        "version": "2024.02.29",
        "links": [
            ("CurseForge (공식)", "More Umbrella Variations in World | LittleMsSam", "https://www.curseforge.com/sims4/mods/more-umbrella-variations-in-world")
        ]
    },
    {
        "keywords": [
            "littlemssam_rsm_gp_do_restaurantfastercooking.package",
            "littlemssam_rsm_gp_do_restaurantfastercooking.zip",
            "littlemssam_rsm_gp_do_restaurantfastercooking",
            "restaurantfastercooking",
            "restaurant faster cooking",
            "restaurant_faster_cooking",
        ],
        "name": "Restaurant Faster Cooking",
        "creator": "LittleMsSam",
        "mod_title": "Restaurant Faster Cooking",
        "override_mod_title": True,
        "version": "2024.05.29",
        "links": [
            ("CurseForge (공식)", "Restaurant Faster Cooking | LittleMsSam", "https://www.curseforge.com/sims4/mods/rsm-dine-out-restaurant-faster-cooking")
        ]
    },
    {
        "keywords": [
            "lotharihoe_revampedphonecalls.package",
            "lotharihoe_revampedphonecalls.zip",
            "lotharihoe_revampedphonecalls",
            "revampedphonecalls",
            "revamped phone calls",
            "revamped_phone_calls",
        ],
        "name": "Revamped Phone Calls",
        "creator": "lotharihoe",
        "mod_title": "Revamped Phone Calls",
        "override_mod_title": True,
        "version": "2.0.3",
        "links": [
            ("CurseForge (공식)", "Revamped Phone Calls | lotharihoe", "https://www.curseforge.com/sims4/mods/revamped-phone-calls")
        ]
    },
    {
        "keywords": [
            "lotharihoe_phonecalloverhaul.package",
            "lotharihoe_phonecalloverhaul.ts4script",
            "lotharihoe_phonecalloverhaul.zip",
            "lotharihoe_phonecalloverhaul",
            "phonecalloverhaul",
            "phone call overhaul",
            "phone_call_overhaul",
        ],
        "name": "Phone Call Overhaul",
        "creator": "lotharihoe",
        "mod_title": "Phone Call Overhaul",
        "override_mod_title": True,
        "version": "3.0.4 (핫픽스)",
        "links": [
            ("CurseForge (공식)", "Phone Call Overhaul | lotharihoe", "https://www.curseforge.com/sims4/mods/phone-call-overhaul")
        ]
    },
    {
        "keywords": [
            "lotharihoe_walkfaster.package",
            "lotharihoe_walkfaster.zip",
            "lotharihoe_walkfaster",
            "walkfaster",
            "walk faster",
            "walk_faster",
        ],
        "name": "Walk Faster",
        "creator": "lotharihoe",
        "mod_title": "Walk Faster",
        "override_mod_title": True,
        "version": "1.0.0",
        "links": [
            ("CurseForge (공식)", "Walk Faster | lotharihoe", "https://www.curseforge.com/sims4/mods/walk-faster")
        ]
    },
    {
        "keywords": [
            "meraki_kids_jump_on_the_bed.package",
            "meraki_kids_jump_on_the_bed.zip",
            "meraki_kids_jump_on_the_bed",
            "kids_jump_on_the_bed",
            "kids can jump on the bed",
            "kids_can_jump_on_the_bed",
        ],
        "name": "Kids Can Jump On The Bed",
        "creator": "Meraki",
        "mod_title": "Kids Can Jump On The Bed",
        "override_mod_title": True,
        "version": "2026.06.17",
        "links": [
            ("CurseForge (공식)", "Kids Can Jump On The Bed | Meraki", "https://www.curseforge.com/sims4/mods/kids-can-jump-on-the-bed")
        ]
    },
    {
        "keywords": [
            "midnitetech_minimods_casnamerandomizer.package",
            "midnitetech_minimods_casnamerandomizer",
            "casnamerandomizer",
            "cas name randomizer",
            "cas_name_randomizer",
        ],
        "name": "CAS Name Randomizer",
        "creator": "midnitetech",
        "mod_title": "CAS Name Randomizer",
        "override_mod_title": True,
        "version": "2024.01.13",
        "links": [
            ("Patreon (공식)", "CAS Name Randomizer | midnitetech", "https://www.patreon.com/midnitetech/posts/cas-name-96416038"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_facialcleanser4all.package",
            "midnitetech_minimods_facialcleanser4all.zip",
            "midnitetech_minimods_facialcleanser4all",
            "facialcleanser4all",
            "facial cleanser 4 all",
            "facial_cleanser_4_all",
        ],
        "name": "Facial Cleanser 4 All",
        "creator": "midnitetech",
        "mod_title": "Facial Cleanser 4 All",
        "override_mod_title": True,
        "version": "2026.05.17",
        "links": [
            ("CurseForge (공식)", "Facial Cleanser 4 All | midnitetech", "https://www.curseforge.com/sims4/mods/facial-cleanser-4-all")
        ]
    },
    {
        "keywords": [
            "midnitetech_minimods_occulteyes_hider.package",
            "midnitetech_minimods_occulteyes_hider",
            "occulteyes_hider",
            "occult eyes hider",
            "occult_eyes_hider",
        ],
        "name": "Occult Eyes Hider",
        "creator": "midnitetech",
        "mod_title": "Occult Eyes Hider",
        "override_mod_title": True,
        "version": "2026.05.27",
        "links": [
            ("Patreon (공식)", "Occult Eyes Hider | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_facepaint_hider.package",
            "midnitetech_minimods_facepaint_hider",
            "facepaint_hider",
            "facepaint hider",
        ],
        "name": "Facepaint Hider",
        "creator": "midnitetech",
        "mod_title": "Facepaint Hider",
        "override_mod_title": True,
        "version": "2022.07.16",
        "links": [
            ("Patreon (공식)", "Facepaint Hider | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_fastertakeshower.package",
            "midnitetech_minimods_fastertakeshower",
            "fastertakeshower",
            "faster take shower",
            "faster_take_shower",
        ],
        "name": "Faster Take Shower",
        "creator": "midnitetech",
        "mod_title": "Faster Take Shower",
        "override_mod_title": True,
        "version": "2022.07.16",
        "links": [
            ("Patreon (공식)", "Faster Take Shower | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_lashes_hider.package",
            "midnitetech_minimods_lashes_hider",
            "lashes_hider",
            "lashes hider",
        ],
        "name": "Lashes Hider",
        "creator": "midnitetech",
        "mod_title": "Lashes Hider",
        "override_mod_title": True,
        "version": "2026.05.17",
        "links": [
            ("Patreon (공식)", "Lashes Hider | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_makeup_hider.package",
            "midnitetech_minimods_makeup_hider",
            "makeup_hider",
            "makeup hider",
        ],
        "name": "Makeup Hider",
        "creator": "midnitetech",
        "mod_title": "Makeup Hider",
        "override_mod_title": True,
        "version": "2026.05.17",
        "links": [
            ("Patreon (공식)", "Makeup Hider | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_switchbranch.package",
            "midnitetech_minimods_switchbranch",
            "switchbranch",
            "switch branch",
            "switch_branch",
        ],
        "name": "Switch Branch",
        "creator": "midnitetech",
        "mod_title": "Switch Branch",
        "override_mod_title": True,
        "version": "2026.07.16",
        "links": [
            ("Patreon (공식)", "Switch Branch | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_bookfix.package",
            "midnitetech_minimods_bookfix",
            "minimods_bookfix",
            "midnitetech book fix",
        ],
        "name": "Book Fix",
        "creator": "midnitetech",
        "mod_title": "Book Fix",
        "override_mod_title": True,
        "version": "2026.08.22",
        "links": [
            ("Patreon (공식)", "Book Fix | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "midnitetech_minimods_styledlooks_hider.package",
            "midnitetech_minimods_styledlooks_hider",
            "styledlooks_hider",
            "styled looks hider",
            "styled_looks_hider",
        ],
        "name": "Styled Looks Hider",
        "creator": "midnitetech",
        "mod_title": "Styled Looks Hider",
        "override_mod_title": True,
        "version": "2026.10.29",
        "links": [
            ("Patreon (공식)", "Styled Looks Hider | midnitetech", "https://www.patreon.com/midnitetech/posts/mini-mods-69172769"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ],
    },
    {
        "keywords": [
            "rvsn_inkforyourself_customjournal_1_0_3.package",
            "rvsn_inkforyourself_customjournal",
            "rvsn_inkforyourself",
            "inkforyourself",
            "ink for yourself memory keeper",
            "ink_for_yourself_memory_keeper",
            "ink for yourself",
        ],
        "name": "Ink For Yourself Memory Keeper",
        "creator": "RAVASHEEN",
        "mod_title": "Ink For Yourself Memory Keeper",
        "override_mod_title": True,
        "version": "1.0.3",
        "links": [
            ("공식 웹사이트", "Ink For Yourself Memory Keeper | RAVASHEEN", "https://ravasheen.com/download/ink-for-yourself-memory-keeper/")
        ]
    },
    {
        "keywords": [
            "andirz_takeitoff_core_v.4.2.3.package",
            "andirz_takeitoff_addon_alwayskeepglasses.package",
            "andirz_takeitoff_addon_alwayskeephats.package",
            "andirz_takeitoff_addon_relaxingwithshoes.package",
            "andirz_takeitoff_addon_relaxingwithsocks.package",
            "andirz_takeitoff_v.4.2.3.zip",
            "andirz_takeitoff",
            "take it off: no shoes! no accessories!",
            "no-shoes-no-accessories",
            "no shoes no accessories",
        ],
        "name": "Take It Off: No Shoes! No Accessories!",
        "creator": "Andirz",
        "mod_title": "Take It Off: No Shoes! No Accessories!",
        "override_mod_title": True,
        "version": "4.2.3",
        "requires_option_modal": True,
        "option_modal_prompt": "본체(CORE) 모드는 필수 설치되며, 아래 세부 애드온 4종은 원하는 항목만 선택해 함께 설치할 수 있습니다.",
        "option_presets": [
            {
                "file_name": "Andirz_TakeItOff_CORE_v.4.2.3.package",
                "label": "Take It Off 본체 CORE (v4.2.3 · 필수)",
                "description": "Andirz_TakeItOff_CORE_v.4.2.3.package",
            },
        ],
        "optional_addons": [
            {
                "file_name": "Andirz_TakeItOff_Addon_AlwaysKeepGlasses.package",
                "label": "Always Keep Glasses (안경 유지 · 선택)",
            },
            {
                "file_name": "Andirz_TakeItOff_Addon_AlwaysKeepHats.package",
                "label": "Always Keep Hats (모자 유지 · 선택)",
            },
            {
                "file_name": "Andirz_TakeItOff_Addon_RelaxingWithShoes.package",
                "label": "Relaxing With Shoes (신발 착용 휴식 · 선택)",
            },
            {
                "file_name": "Andirz_TakeItOff_Addon_RelaxingWithSocks.package",
                "label": "Relaxing With Socks (양말 착용 휴식 · 선택)",
            },
        ],
        "links": [
            ("CurseForge (공식)", "Take It Off: No Shoes! No Accessories! | Andirz", "https://www.curseforge.com/sims4/mods/no-shoes-no-accessories")
        ]
    },
    {
        "keywords": [
            "pandasama_cosleeping_mod.package",
            "pandasama_cosleeping_mod",
            "pandasama_cosleeping",
            "toddler co-sleeping mod",
            "toddler_co_sleeping_mod",
            "co-sleeping mod",
        ],
        "name": "Toddler Co-Sleeping Mod",
        "creator": "Pandasama",
        "mod_title": "Toddler Co-Sleeping Mod",
        "override_mod_title": True,
        "version": "2025.10.17",
        "links": [
            ("Pandasama Official (공식)", "Toddler Co-Sleeping Mod | Pandasama", "https://www.pandasama.com/mods/toddler-co-sleeping-mod/")
        ]
    },
    {
        "keywords": [
            "simmattically_noblur.package",
            "simmattically_noblur.zip",
            "simmattically_noblur",
            "no depth of field blur",
            "no_depth_of_field_blur",
            "no-depth-of-field-blur",
        ],
        "name": "No Depth of Field Blur",
        "creator": "SimMattically",
        "mod_title": "No Depth of Field Blur",
        "override_mod_title": True,
        "version": "2023.09.02",
        "links": [
            ("CurseForge (공식)", "No Depth of Field Blur | SimMattically", "https://www.curseforge.com/sims4/mods/no-depth-of-field-blur")
        ]
    },
    {
        "keywords": [
            "sims4me_morefacetofaceconversation.package",
            "sims4me_morefacetofaceconversation.zip",
            "sims4me_morefacetofaceconversation",
            "morefacetofaceconversation",
            "more face to face conversation",
            "more_face_to_face_conversation",
        ],
        "name": "More Face to Face Conversation",
        "creator": "sims4me",
        "mod_title": "More Face to Face Conversation",
        "override_mod_title": True,
        "version": "2025.06.20",
        "links": [
            ("CurseForge (공식)", "More Face to Face Conversation | sims4me", "https://www.curseforge.com/sims4/mods/more-face-to-face-conversation")
        ]
    },
    {
        "keywords": [
            "sims4me_activitypreferencestweak.package",
            "sims4me_activitypreferencestweak.zip",
            "sims4me_activitypreferencestweak",
            "activitypreferencestweak",
            "activity preferences tweak",
            "activity_preferences_tweak",
        ],
        "name": "Activity Preferences Tweak",
        "creator": "sims4me",
        "mod_title": "Activity Preferences Tweak",
        "override_mod_title": True,
        "version": "2026.04.12",
        "links": [
            ("CurseForge (공식)", "Activity Preferences Tweak | sims4me", "https://www.curseforge.com/sims4/mods/activity-preferences-tweak")
        ]
    },
    {
        "keywords": [
            "sims4me_apologyfix.package",
            "sims4me_apologyfix.zip",
            "sims4me_apologyfix",
            "apologyfix",
            "apology fix",
            "apology_fix",
        ],
        "name": "Apology Fix",
        "creator": "sims4me",
        "mod_title": "Apology Fix",
        "override_mod_title": True,
        "version": "2025.04.10",
        "links": [
            ("CurseForge (공식)", "Apology Fix | sims4me", "https://www.curseforge.com/sims4/mods/apology-fix")
        ]
    },
    {
        "keywords": [
            "sims4me_asktoleaveoverhaul_invitein.package",
            "sims4me_asktoleaveoverhaul_invitein.zip",
            "sims4me_asktoleaveoverhaul_invitein",
            "asktoleaveoverhaul_invitein",
            "invite in overhaul",
            "invite_in_overhaul",
        ],
        "name": "Invite In Overhaul",
        "creator": "sims4me",
        "mod_title": "Invite In Overhaul",
        "override_mod_title": True,
        "version": "2025.11.07",
        "links": [
            ("CurseForge (공식)", "Invite In Overhaul | sims4me", "https://www.curseforge.com/sims4/mods/invite-in-overhaul-base-game-version")
        ]
    },
    {
        "keywords": [
            "sims4me_autonomousboygirlfriend.package",
            "sims4me_autonomousboygirlfriend.zip",
            "sims4me_autonomousboygirlfriend",
            "autonomousboygirlfriend",
            "autonomous boyfriend/girlfriend",
            "autonomous-boyfriend-girlfriend",
        ],
        "name": "Autonomous Boyfriend/Girlfriend",
        "creator": "sims4me",
        "mod_title": "Autonomous Boyfriend/Girlfriend",
        "override_mod_title": True,
        "version": "2026.03.14",
        "links": [
            ("CurseForge (공식)", "Autonomous Boyfriend/Girlfriend | sims4me", "https://www.curseforge.com/sims4/mods/autonomous-boyfriend-girlfriend")
        ]
    },
    {
        "keywords": [
            "sims4me_autonomoussharebignews.package",
            "sims4me_autonomoussharebignews.zip",
            "sims4me_autonomoussharebignews",
            "autonomoussharebignews",
            "autonomous share big news",
            "autonomous_share_big_news",
        ],
        "name": "Autonomous Share Big News",
        "creator": "sims4me",
        "mod_title": "Autonomous Share Big News",
        "override_mod_title": True,
        "version": "2025.09.29",
        "links": [
            ("CurseForge (공식)", "Autonomous Share Big News | sims4me", "https://www.curseforge.com/sims4/mods/autonomous-share-big-news")
        ]
    },
    {
        "keywords": [
            "sims4me_conversationtweak_fewerautonomousintroductions.package",
            "sims4me_conversationtweak_fewerautonomousintroductions.zip",
            "sims4me_conversationtweak_fewerautonomousintroductions",
            "fewerautonomousintroductions",
            "fewer autonomous introductions",
            "fewer_autonomous_introductions",
        ],
        "name": "Fewer Autonomous Introductions",
        "creator": "sims4me",
        "mod_title": "Fewer Autonomous Introductions",
        "override_mod_title": True,
        "version": "2026.10.26",
        "links": [
            ("CurseForge (공식)", "Fewer Autonomous Introductions | sims4me", "https://www.curseforge.com/sims4/mods/fewer-autonomous-introductions-conversation-tweak")
        ]
    },
    {
        "keywords": [
            "sims4me_friendlycoworkersandclassmates.package",
            "sims4me_friendlycoworkersandclassmates.zip",
            "sims4me_friendlycoworkersandclassmates",
            "friendlycoworkersandclassmates",
            "friendly coworkers & classmates",
            "friendly-coworkers-classmates",
        ],
        "name": "Friendly Coworkers & Classmates",
        "creator": "sims4me",
        "mod_title": "Friendly Coworkers & Classmates",
        "override_mod_title": True,
        "version": "2025.03.08",
        "links": [
            ("CurseForge (공식)", "Friendly Coworkers & Classmates | sims4me", "https://www.curseforge.com/sims4/mods/friendly-coworkers-classmates")
        ]
    },
    {
        "keywords": [
            "sims4me_lessautonomouscomputer.package",
            "sims4me_lessautonomouscomputer.zip",
            "sims4me_lessautonomouscomputer",
            "lessautonomouscomputer",
            "base game less autonomous computer",
            "less autonomous computer",
        ],
        "name": "Base Game Less Autonomous Computer",
        "creator": "sims4me",
        "mod_title": "Base Game Less Autonomous Computer",
        "override_mod_title": True,
        "version": "2026.05.04",
        "links": [
            ("CurseForge (공식)", "Base Game Less Autonomous Computer | sims4me", "https://www.curseforge.com/sims4/mods/base-game-less-autonomous-computer")
        ]
    },
    {
        "keywords": [
            "sims4me_lessemotionidles.package",
            "sims4me_lessemotionidles.zip",
            "sims4me_lessemotionidles",
            "lessemotionidles",
            "less emotion idles",
            "less_emotion_idles",
        ],
        "name": "Less Emotion Idles",
        "creator": "sims4me",
        "mod_title": "Less Emotion Idles",
        "override_mod_title": True,
        "version": "2025.02.11",
        "links": [
            ("CurseForge (공식)", "Less Emotion Idles | sims4me", "https://www.curseforge.com/sims4/mods/less-emotion-idles")
        ]
    },
    {
        "keywords": [
            "sims4me_lesssickness.package",
            "sims4me_lesssickness.zip",
            "sims4me_lesssickness",
            "lesssickness",
            "less sickness",
            "less_sickness",
        ],
        "name": "Less Sickness",
        "creator": "sims4me",
        "mod_title": "Less Sickness",
        "override_mod_title": True,
        "version": "2025.03.28",
        "links": [
            ("CurseForge (공식)", "Less Sickness | sims4me", "https://www.curseforge.com/sims4/mods/less-sickness")
        ]
    },
    {
        "keywords": [
            "sims4me_longerprom.package",
            "sims4me_longerprom.zip",
            "sims4me_longerprom",
            "longerprom",
            "longer prom",
            "longer_prom",
        ],
        "name": "Longer Prom",
        "creator": "sims4me",
        "mod_title": "Longer Prom",
        "override_mod_title": True,
        "version": "2024.11.13",
        "links": [
            ("CurseForge (공식)", "Longer Prom | sims4me", "https://www.curseforge.com/sims4/mods/longer-prom")
        ]
    },
    {
        "keywords": [
            "sims4me_morewelcome.package",
            "sims4me_morewelcome.zip",
            "sims4me_morewelcome",
            "morewelcome",
            "more welcome",
            "more_welcome",
        ],
        "name": "More Welcome",
        "creator": "sims4me",
        "mod_title": "More Welcome",
        "override_mod_title": True,
        "version": "2021.12.05",
        "links": [
            ("공식 웹사이트", "More Welcome | sims4me", "https://www.seebee.de/sims4me/mods/sims4me_morewelcome.zip")
        ]
    },
    {
        "keywords": [
            "sims4me_noautonomousphone.package",
            "sims4me_noautonomousphone.zip",
            "sims4me_noautonomousphone",
            "noautonomousphone",
            "no autonomous phone",
            "no_autonomous_phone",
        ],
        "name": "No Autonomous Phone",
        "creator": "sims4me",
        "mod_title": "No Autonomous Phone",
        "override_mod_title": True,
        "version": "2026.04.03",
        "links": [
            ("CurseForge (공식)", "No Autonomous Phone | sims4me", "https://www.curseforge.com/sims4/mods/base-module-no-autonomous-phone")
        ]
    },
    {
        "keywords": [
            "tmex-modguard.ts4script",
            "tmex-modguard",
            "tmex_modguard",
            "tmex_mg_hook",
            "modguard",
            "mod guard",
            "mod_guard",
        ],
        "name": "ModGuard",
        "creator": "TwistedMexi",
        "mod_title": "ModGuard",
        "override_mod_title": True,
        "version": "1.5",
        "links": [
            ("Patreon (공식)", "ModGuard v1.5 | TwistedMexi", "https://www.patreon.com/TwistedMexi/posts/modguard-mod-v1-98126153"),
            ("Patreon 채널", "TwistedMexi Official Patreon", "https://www.patreon.com/TwistedMexi"),
        ]
    },
    {
        "keywords": [
            "sims4me_normalhugisnocrassact.package",
            "sims4me_normalhugisnocrassact.zip",
            "sims4me_normalhugisnocrassact",
            "normalhugisnocrassact",
            "normal hug is no crass act",
            "normal_hug_is_no_crass_act",
        ],
        "name": "Normal Hug Is No Crass Act",
        "creator": "sims4me",
        "mod_title": "Normal Hug Is No Crass Act",
        "override_mod_title": True,
        "version": "2026.02.15",
        "links": [
            ("CurseForge (공식)", "Normal Hug Is No Crass Act | sims4me", "https://www.curseforge.com/sims4/mods/normal-hug-is-no-crass-act"),
        ]
    },
    {
        "keywords": [
            "sims4me_nowalkbyswimmers.package",
            "sims4me_nowalkbyswimmers.zip",
            "sims4me_nowalkbyswimmers",
            "nowalkbyswimmers",
            "no walkby swimmers",
            "no_walkby_swimmers",
        ],
        "name": "No Walkby Swimmers",
        "creator": "sims4me",
        "mod_title": "No Walkby Swimmers",
        "override_mod_title": True,
        "version": "2026.02.19",
        "links": [
            ("CurseForge (공식)", "No Walkby Swimmers | sims4me", "https://www.curseforge.com/sims4/mods/no-walkby-swimmers"),
        ]
    },
    {
        "keywords": [
            "simularity-energy-drinks-coffee.package",
            "simularity-energy-drinks-other.package",
            "simularity-energy-drinks-soda.package",
            "simularity-energy-drinks-tea.package",
            "simularity-sleepy-drinks.package",
            "simularity-energy-drinks.zip",
            "simularity-energy-drinks",
            "simularity_energy_drinks",
            "simularity-sleepy-drinks",
            "simularity_sleepy_drinks",
            "increased energy from drinks",
            "increased_energy_from_drinks",
        ],
        "name": "Increased Energy from Drinks",
        "creator": "Simularity",
        "mod_title": "Increased Energy from Drinks",
        "override_mod_title": True,
        "version": "2026.11.09",
        "preferred_archive_name": "simularity-energy-drinks.zip",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 ZIP 내 5개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (5개 파일 모두 다운로드)",
                "description": "simularity-energy-drinks.zip 내부 5개 파일(Coffee, Tea, Soda, Other, Sleepy Drinks)을 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "ZIP 압축 파일 내 5개 파일 중 원하는 항목만 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {"file_name": "simularity-energy-drinks-coffee.package", "label": "Coffee (커피 에너지 증가)"},
            {"file_name": "simularity-energy-drinks-tea.package", "label": "Tea (차 에너지 증가)"},
            {"file_name": "simularity-energy-drinks-soda.package", "label": "Soda (탄산음료 에너지 증가)"},
            {"file_name": "simularity-energy-drinks-other.package", "label": "Other (기타 음료 에너지 증가)"},
            {"file_name": "simularity-sleepy-drinks.package", "label": "Sleepy Drinks (우유·카모마일 등 수면 유도 애드온)"},
        ],
        "links": [
            ("공식 웹사이트", "Increased Energy from Drinks | Simularity", "https://simularity.cc/increased-energy-from-drinks/"),
        ]
    },
    {
        "keywords": [
            "sonozakisisters_remove_shoes_in_water.package",
            "sonozakisisters_remove_shoes_in_water",
            "remove_shoes_in_water",
            "remove shoes in water",
            "removeshoesinwater",
        ],
        "name": "Remove Shoes in Water",
        "creator": "SonozakiSisters",
        "mod_title": "Remove Shoes in Water",
        "override_mod_title": True,
        "version": "2026.09.10",
        "links": [
            ("Patreon (공식)", "Remove Shoes in Water | SonozakiSisters", "https://www.patreon.com/SonozakiSistersSims4/posts/remove-shoes-in-157576010"),
            ("Patreon 채널", "SonozakiSisters Official Patreon", "https://www.patreon.com/SonozakiSistersSims4"),
        ]
    },
    {
        "keywords": [
            "tyjokr_avoidme.package",
            "tyjokr_avoidme.zip",
            "tyjokr_avoidme",
            "avoidme",
            "avoid me",
            "avoid_me",
        ],
        "name": "Avoid Me",
        "creator": "tyjokr",
        "mod_title": "Avoid Me",
        "override_mod_title": True,
        "version": "2026.12.01",
        "links": [
            ("CurseForge (공식)", "Avoid Me | tyjokr", "https://www.curseforge.com/sims4/mods/avoid-me"),
        ]
    },
    {
        "keywords": [
            "tyjokr_interests.package",
            "tyjokr_interests.ts4script",
            "tyjokr_interests.zip",
            "tyjokr_interests",
            "tyjokr interests",
        ],
        "name": "Interests",
        "creator": "tyjokr",
        "mod_title": "Interests",
        "override_mod_title": True,
        "version": "2026.12.15",
        "links": [
            ("CurseForge (공식)", "Interests | tyjokr", "https://www.curseforge.com/sims4/mods/interests"),
        ]
    },
    {
        "keywords": [
            "tyjokr_romancesuccesstweaks.package",
            "tyjokr_romancesuccesstweaks.zip",
            "tyjokr_romancesuccesstweaks",
            "romancesuccesstweaks",
            "romance success tweaks",
            "romance_success_tweaks",
        ],
        "name": "Romance Success Tweaks",
        "creator": "tyjokr",
        "mod_title": "Romance Success Tweaks",
        "override_mod_title": True,
        "version": "2026.09.23",
        "links": [
            ("CurseForge (공식)", "Romance Success Tweaks | tyjokr", "https://www.curseforge.com/sims4/mods/romance-success-tweaks"),
        ]
    },
    {
        "keywords": [
            "tyjokr_socialvariety_moreautonomoussocials.package",
            "tyjokr_socialvariety_interactioncooldowns.package",
            "tyjokr_socialvariety_sensibleinteractions.package",
            "tyjokr_socialvariety_sensibleautonomy.package",
            "tyjokr_socialvariety_moddedinteractioncooldowns.package",
            "tyjokr_socialvariety.zip",
            "tyjokr_socialvariety",
            "socialvariety",
            "social variety",
            "social_variety",
        ],
        "name": "Social Variety",
        "creator": "tyjokr",
        "mod_title": "Social Variety",
        "override_mod_title": True,
        "version": "2026.04.10",
        "preferred_archive_name": "tyjokr_SocialVariety.zip",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 ZIP 내 5개 모듈 모두 설치 / '선택 다운로드' 시 원하는 모듈만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (5개 파일 모두 다운로드)",
                "description": "tyjokr_SocialVariety.zip 내부 5개 독립 모듈을 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "ZIP 압축 파일 내 5개 모듈 중 원하는 항목만 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {"file_name": "tyjokr_SocialVariety_MoreAutonomousSocials.package", "label": "More Autonomous Socials (자율 소셜 행동 확장)"},
            {"file_name": "tyjokr_SocialVariety_InteractionCooldowns.package", "label": "Interaction Cooldowns (상호작용 재사용 대기시간)"},
            {"file_name": "tyjokr_SocialVariety_SensibleInteractions.package", "label": "Sensible Interactions (합리적 상호작용 조건)"},
            {"file_name": "tyjokr_SocialVariety_SensibleAutonomy.package", "label": "Sensible Autonomy (합리적 자율 행동)"},
            {"file_name": "tyjokr_SocialVariety_ModdedInteractionCooldowns.package", "label": "Modded Interaction Cooldowns (모드 상호작용 재사용 대기시간)"},
        ],
        "links": [
            ("CurseForge (공식)", "Social Variety | tyjokr", "https://www.curseforge.com/sims4/mods/social-variety"),
        ]
    },
    {
        "keywords": [
            "waffle_quality_phone_selifes.package",
            "waffle_quality_phone_selifes",
            "waffle_quality_phone_selfies",
            "quality_phone_selifes",
            "quality_phone_selfies",
            "high quality phone selfies",
            "high_quality_phone_selfies",
        ],
        "name": "High Quality Phone Selfies",
        "creator": "Waffle",
        "mod_title": "High Quality Phone Selfies",
        "override_mod_title": True,
        "version": "2026.05.17",
        "links": [
            ("Patreon (공식)", "High Quality Phone Selfies | Waffle", "https://www.patreon.com/waffle_mix_ins/posts/high-quality-158526140"),
            ("Patreon 채널", "Waffle Official Patreon", "https://www.patreon.com/waffle_mix_ins"),
        ]
    },
    {
        "keywords": [
            "playgroundallages.package",
            "playgroundteens.package",
            "playgroundallages-inctoddlers.rar",
            "playgroundallages.rar",
            "playgroundteens.rar",
            "playgroundallages",
            "playgroundteens",
            "teens and adults can play on playgrounds",
            "teens_and_adults_can_play_on_playgrounds",
        ],
        "name": "Teens and Adults Can Play on Playgrounds",
        "creator": "tecnic",
        "mod_title": "Teens and Adults Can Play on Playgrounds",
        "override_mod_title": True,
        "version": "2023.03.28",
        "requires_option_modal": True,
        "option_modal_prompt": "3가지 버전 중 1개만 선택해 설치해 주세요. (동시 설치 불가)",
        "option_presets": [
            {
                "file_name": "PlaygroundAllAges-IncToddlers.rar",
                "label": "PlaygroundAllAges-IncToddlers (유아·어린이·청소년·성인 포함 최신 버전 · 택1)",
                "description": "PlaygroundAllAges.package (유아 포함 전 연령, 노인 제외)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=2041787&v=1629276736",
                "match_tokens": ["playgroundallages.package"],
            },
            {
                "file_name": "PlaygroundAllAges.rar",
                "label": "PlaygroundAllAges (어린이·청소년·청년·성인 버전 · 택1)",
                "description": "PlaygroundAllAges.package (유아·노인 제외)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=1899781&v=1579702681",
            },
            {
                "file_name": "PlaygroundTeens.rar",
                "label": "PlaygroundTeens (어린이·청소년 전용 버전 · 택1)",
                "description": "PlaygroundTeens.package (성인 제외, 어린이·청소년만 이용)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=1899782&v=1579702705",
                "match_tokens": ["playgroundteens.package"],
            },
        ],
        "links": [
            ("ModTheSims", "Teens and Adults Can Play on Playgrounds | tecnic", "https://modthesims.info/d/637343/teens-and-adults-can-play-on-playgrounds.html"),
        ]
    },
    {
        "keywords": [
            "ellesimsworld_attachmentstyles_core.package",
            "ellesimsworld_attachmentstylestunings.package",
            "ellesimsworld_attachmentstyles.zip",
            "ellesimsworld_attachmentstyles",
            "attachmentstyles_core",
            "attachmentstylestunings",
            "attachment styles",
            "attachment_styles",
        ],
        "name": "Attachment Styles",
        "creator": "ellesimsworld",
        "mod_title": "Attachment Styles",
        "override_mod_title": True,
        "version": "2026.07.04",
        "links": [
            ("Patreon (공식)", "Attachment Styles | ellesimsworld", "https://www.patreon.com/ellesimsworld/posts/download-styles-109014111"),
            ("Patreon 채널", "ellesimsworld Official Patreon", "https://www.patreon.com/ellesimsworld"),
        ]
    },
    {
        "keywords": [
            "ellesimsworld_romantica_core.package",
            "ellesimsworld_romantica_tunings.package",
            "ellesimsworld_loveydovey_addon.package",
            "ellesimsworld_romantica.zip",
            "ellesimsworld_romantica",
            "romantica_core",
            "romantica_tunings",
            "loveydovey_addon",
            "romantica: a lover's type mod",
            "romantica",
        ],
        "name": "Romantica: A Lover's Type Mod",
        "creator": "ellesimsworld",
        "mod_title": "Romantica: A Lover's Type Mod",
        "override_mod_title": True,
        "version": "2026.07.04",
        "requires_option_modal": True,
        "option_modal_prompt": "본체(CORE + TUNINGS) 모드는 필수 설치되며, 아래 Lovey Dovey 애드온은 원하는 경우 선택해 함께 설치할 수 있습니다.",
        "option_presets": [
            {
                "file_name": "ellesimsworld_Romantica_CORE.package",
                "label": "Romantica 본체 (CORE + TUNINGS · 필수)",
                "description": "ellesimsworld_Romantica_CORE.package, ellesimsworld_Romantica_TUNINGS.package",
            },
        ],
        "optional_addons": [
            {
                "file_name": "ellesimsworld_LoveyDovey_ADDON.package",
                "label": "Lovey Dovey Addon (일반 로맨스 상호작용 10종 추가 · 선택)",
            },
        ],
        "links": [
            ("Patreon (공식)", "Romantica: A Lover's Type Mod | ellesimsworld", "https://www.patreon.com/ellesimsworld/posts/download-lovers-137991992"),
            ("Patreon 채널", "ellesimsworld Official Patreon", "https://www.patreon.com/ellesimsworld"),
        ]
    },
    {
        "keywords": [
            "alisrabbo_attraction_based_crushes.package",
            "alisrabbo_attraction_based_crushes",
            "attraction_based_crushes",
            "attraction based crushes",
            "attractionbasedcrushes",
        ],
        "name": "Attraction Based Crushes",
        "creator": "alisrabbo",
        "mod_title": "Attraction Based Crushes",
        "override_mod_title": True,
        "version": "2024.08.06",
        "links": [
            ("Patreon (공식)", "Attraction Based Crushes | alisrabbo", "https://www.patreon.com/alisrabbo/posts/attraction-based-109602125"),
            ("Patreon 채널", "alisrabbo Official Patreon", "https://www.patreon.com/alisrabbo"),
        ]
    },
    {
        "keywords": [
            "batsandbabydolls_adultsgetcrushesfix.package",
            "batsandbabydolls_adultsgetcrushesfix.rar",
            "batsandbabydolls_adultsgetcrushesfix",
            "adultsgetcrushesfix",
            "adults get crushes fix",
            "adults_get_crushes_fix",
        ],
        "name": "Adults Get Crushes FIX",
        "creator": "batsandbabydolls",
        "mod_title": "Adults Get Crushes FIX",
        "override_mod_title": True,
        "version": "2023.10.24",
        "links": [
            ("ModTheSims", "Adults Get Crushes FIX | batsandbabydolls", "https://modthesims.info/d/679628/adults-get-crushes-fix.html"),
        ]
    },
    {
        "keywords": [
            "kiarasims4mods_singer_career.package",
            "kiarasims4mods_singer_career.zip",
            "kiarasims4mods_singer_career",
            "singer_career",
            "singer career",
        ],
        "name": "Singer Career",
        "creator": "KiaraSims4Mods",
        "mod_title": "Singer Career",
        "override_mod_title": True,
        "version": "2026.05.19",
        "links": [
            ("CurseForge (공식)", "Singer Career | KiaraSims4Mods", "https://www.curseforge.com/sims4/mods/singer-career"),
        ]
    },
    {
        "keywords": [
            "midnitetech_career_banking.package",
            "midnitetech_career_banking.zip",
            "midnitetech_career_banking",
            "career_banking",
            "classic-careers-collection-banking",
            "banking (classic careers collection)",
        ],
        "name": "Banking",
        "creator": "midnitetech",
        "mod_title": "Banking",
        "override_mod_title": True,
        "version": "2026.07.21",
        "links": [
            ("CurseForge (공식)", "Banking (Classic Careers Collection) | midnitetech", "https://www.curseforge.com/sims4/mods/classic-careers-collection-banking"),
        ]
    },
    {
        "keywords": [
            "midnitetech_career_hacker.package",
            "midnitetech_career_hacker.zip",
            "midnitetech_career_hacker",
            "career_hacker",
            "classic-careers-collection-cybersecurity-hacker",
            "cybersecurity hacker",
            "cybersecurity_hacker",
        ],
        "name": "CyberSecurity Hacker",
        "creator": "midnitetech",
        "mod_title": "CyberSecurity Hacker",
        "override_mod_title": True,
        "version": "2026.07.21",
        "links": [
            ("CurseForge (공식)", "CyberSecurity Hacker (Classic Careers Collection) | midnitetech", "https://www.curseforge.com/sims4/mods/classic-careers-collection-cybersecurity-hacker"),
        ]
    },
    {
        "keywords": [
            "midnitetech_career_hr.package",
            "midnitetech_career_hr.zip",
            "midnitetech_career_hr",
            "career_hr",
            "classic-careers-collection-hr",
            "hr (classic careers collection)",
        ],
        "name": "HR",
        "creator": "midnitetech",
        "mod_title": "HR",
        "override_mod_title": True,
        "version": "2026.07.21",
        "links": [
            ("CurseForge (공식)", "HR (Classic Careers Collection) | midnitetech", "https://www.curseforge.com/sims4/mods/classic-careers-collection-hr"),
        ]
    },
    {
        "keywords": [
            "midnitetech_career_it.package",
            "midnitetech_career_it.zip",
            "midnitetech_career_it",
            "career_it",
            "classic-careers-collection-it-systems-support",
            "it systems & support",
            "it_systems_support",
        ],
        "name": "IT Systems & Support",
        "creator": "midnitetech",
        "mod_title": "IT Systems & Support",
        "override_mod_title": True,
        "version": "2026.07.21",
        "links": [
            ("CurseForge (공식)", "IT Systems & Support (Classic Careers Collection) | midnitetech", "https://www.curseforge.com/sims4/mods/classic-careers-collection-it-systems-support"),
        ]
    },
    {
        "keywords": [
            "midnitetech_career_librarian.package",
            "midnitetech_career_librarian.zip",
            "midnitetech_career_librarian",
            "career_librarian",
            "librarian-career-semi-active",
            "librarian career",
            "librarian_career",
        ],
        "name": "Librarian Career",
        "creator": "midnitetech",
        "mod_title": "Librarian Career",
        "override_mod_title": True,
        "version": "2026.07.21",
        "links": [
            ("CurseForge (공식)", "Librarian Career (Semi-Active) | midnitetech", "https://www.curseforge.com/sims4/mods/librarian-career-semi-active"),
        ]
    },
    {
        "keywords": [
            "midnitetech_career_literarypublicist.package",
            "midnitetech_career_literarypublicist.zip",
            "midnitetech_career_literarypublicist",
            "career_literarypublicist",
            "literary-publicist-career",
            "literary publicist career",
            "literary_publicist_career",
        ],
        "name": "Literary Publicist Career",
        "creator": "midnitetech",
        "mod_title": "Literary Publicist Career",
        "override_mod_title": True,
        "version": "2026.07.21",
        "links": [
            ("CurseForge (공식)", "Literary Publicist Career | midnitetech", "https://www.curseforge.com/sims4/mods/literary-publicist-career"),
        ]
    },
    {
        "keywords": [
            "midnitetech_career_retail_pack.package",
            "midnitetech_career_retail_pack.zip",
            "midnitetech_career_retail_pack",
            "career_retail_pack",
            "retail-career-pack-full-time",
            "retail career pack",
            "retail_career_pack",
        ],
        "name": "Retail Career Pack",
        "creator": "midnitetech",
        "mod_title": "Retail Career Pack",
        "override_mod_title": True,
        "version": "2026.11.12",
        "links": [
            ("CurseForge (공식)", "Retail Career Pack (Full-Time) | midnitetech", "https://www.curseforge.com/sims4/mods/retail-career-pack-full-time"),
        ]
    },
    {
        "keywords": [
            "midnitetech_careers_accounting.package",
            "midnitetech_careers_advertising.package",
            "midnitetech_careers_airline.package",
            "midnitetech_careers_archaeology.package",
            "midnitetech_careers_astronomer.package",
            "midnitetech_careers_autoshop.package",
            "midnitetech_careers_bodyartist.package",
            "midnitetech_careers_bookstoreclerk.package",
            "midnitetech_careers_catlover.package",
            "midnitetech_careers_charityfundraiser.package",
            "midnitetech_careers_chocolatier.package",
            "midnitetech_careers_clubleader.package",
            "midnitetech_careers_crafter.package",
            "midnitetech_careers_cropfarmer.package",
            "midnitetech_careers_customerservice.package",
            "midnitetech_careers_dentist.package",
            "midnitetech_careers_dietitian.package",
            "midnitetech_careers_disneyworld.package",
            "midnitetech_careers_dogtrainer.package",
            "midnitetech_careers_dogwalker.package",
            "midnitetech_careers_education.package",
            "midnitetech_careers_environmentalscientist.package",
            "midnitetech_careers_film.package",
            "midnitetech_careers_firefighter.package",
            "midnitetech_careers_fitness.package",
            "midnitetech_careers_gatherer.package",
            "midnitetech_careers_groceryretailworker.package",
            "midnitetech_careers_grocerystoreclerk.package",
            "midnitetech_careers_healthandbeauty.package",
            "midnitetech_careers_hotel.package",
            "midnitetech_careers_humanresourcesspecialist.package",
            "midnitetech_careers_hunter.package",
            "midnitetech_careers_icanbe.package",
            "midnitetech_careers_iceroadtrucker.package",
            "midnitetech_careers_interiordesigner.package",
            "midnitetech_careers_islandelementaloracle.package",
            "midnitetech_careers_jewelry.package",
            "midnitetech_careers_journalism.package",
            "midnitetech_careers_journalismteen.package",
            "midnitetech_careers_lawyer.package",
            "midnitetech_careers_makeupartist.package",
            "midnitetech_careers_manuallabor.package",
            "midnitetech_careers_mausoleumclerk.package",
            "midnitetech_careers_medical.package",
            "midnitetech_careers_meteorology.package",
            "midnitetech_careers_model.package",
            "midnitetech_careers_monarchy.package",
            "midnitetech_careers_mortician.package",
            "midnitetech_careers_musician.package",
            "midnitetech_careers_musicproduction.package",
            "midnitetech_careers_nectarmaker.package",
            "midnitetech_careers_nightclub.package",
            "midnitetech_careers_nursing.package",
            "midnitetech_careers_oceanography.package",
            "midnitetech_careers_oceanographyteen.package",
            "midnitetech_careers_optometrist.package",
            "midnitetech_careers_paranormal.package",
            "midnitetech_careers_parttimebeachjobspack.package",
            "midnitetech_careers_photography.package",
            "midnitetech_careers_politics.package",
            "midnitetech_careers_politicsteen.package",
            "midnitetech_careers_privatechef.package",
            "midnitetech_careers_privateinvestigator.package",
            "midnitetech_careers_privatetutoring.package",
            "midnitetech_careers_production.package",
            "midnitetech_careers_psychic.package",
            "midnitetech_careers_psychologist.package",
            "midnitetech_careers_publicist.package",
            "midnitetech_careers_robber.package",
            "midnitetech_careers_slacker.package",
            "midnitetech_careers_spareceptionist.package",
            "midnitetech_careers_spaspecialist.package",
            "midnitetech_careers_sportsagent.package",
            "midnitetech_careers_subwaymaintenance.package",
            "midnitetech_careers_swindler.package",
            "midnitetech_careers_tailoring.package",
            "midnitetech_careers_talkshowhost.package",
            "midnitetech_careers_trustfund.package",
            "midnitetech_careers_veterinary.package",
            "midnitetech_careers_welfarerecipient.package",
            "midnitetech_careers_winterfesttemp.package",
            "midnitetech_careers_witchcraft.package",
            "midnitetech_careers_xtreme.package",
            "objectives.package",
            "midnitetech_careers_",
            "allcareers.zip",
            "allcareers",
            "sims-4-career-67126547",
            "career mega pack",
            "career_mega_pack",
            "career megapack",
        ],
        "name": "Career Mega Pack",
        "creator": "midnitetech",
        "mod_title": "Career Mega Pack",
        "override_mod_title": True,
        "version": "2025.05.31",
        "preferred_archive_name": "AllCareers.zip",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 84개 파일 모두 설치 / '선택 다운로드' 시 원하는 직업 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (84개 파일 모두 다운로드)",
                "description": "AllCareers.zip 내부에서 대체 버전이 있는 16종을 제외한 84개 파일을 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "84개 직업 파일 중 원하는 항목만 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {"file_name": "Midnitetech_Careers_Accounting.package", "label": "Accounting"},
            {"file_name": "Midnitetech_Careers_Advertising.package", "label": "Advertising"},
            {"file_name": "Midnitetech_Careers_Airline.package", "label": "Airline"},
            {"file_name": "Midnitetech_Careers_Archaeology.package", "label": "Archaeology"},
            {"file_name": "Midnitetech_Careers_Astronomer.package", "label": "Astronomer"},
            {"file_name": "Midnitetech_Careers_AutoShop.package", "label": "Auto Shop"},
            {"file_name": "Midnitetech_Careers_BodyArtist.package", "label": "Body Artist"},
            {"file_name": "Midnitetech_Careers_BookstoreClerk.package", "label": "Bookstore Clerk"},
            {"file_name": "Midnitetech_Careers_CatLover.package", "label": "Cat Lover"},
            {"file_name": "Midnitetech_Careers_CharityFundraiser.package", "label": "Charity Fundraiser"},
            {"file_name": "Midnitetech_Careers_Chocolatier.package", "label": "Chocolatier"},
            {"file_name": "Midnitetech_Careers_ClubLeader.package", "label": "Club Leader"},
            {"file_name": "Midnitetech_Careers_Crafter.package", "label": "Crafter"},
            {"file_name": "Midnitetech_Careers_CropFarmer.package", "label": "Crop Farmer"},
            {"file_name": "Midnitetech_Careers_CustomerService.package", "label": "Customer Service"},
            {"file_name": "Midnitetech_Careers_Dentist.package", "label": "Dentist"},
            {"file_name": "Midnitetech_Careers_Dietitian.package", "label": "Dietitian"},
            {"file_name": "Midnitetech_Careers_DisneyWorld.package", "label": "Disney World"},
            {"file_name": "Midnitetech_Careers_DogTrainer.package", "label": "Dog Trainer"},
            {"file_name": "Midnitetech_Careers_DogWalker.package", "label": "Dog Walker"},
            {"file_name": "Midnitetech_Careers_Education.package", "label": "Education"},
            {"file_name": "Midnitetech_Careers_EnvironmentalScientist.package", "label": "Environmental Scientist"},
            {"file_name": "Midnitetech_Careers_Film.package", "label": "Film"},
            {"file_name": "Midnitetech_Careers_Firefighter.package", "label": "Firefighter"},
            {"file_name": "Midnitetech_Careers_Fitness.package", "label": "Fitness"},
            {"file_name": "Midnitetech_Careers_Gatherer.package", "label": "Gatherer"},
            {"file_name": "Midnitetech_Careers_GroceryRetailWorker.package", "label": "Grocery Retail Worker"},
            {"file_name": "Midnitetech_Careers_GroceryStoreClerk.package", "label": "Grocery Store Clerk"},
            {"file_name": "Midnitetech_Careers_HealthAndBeauty.package", "label": "Health And Beauty"},
            {"file_name": "Midnitetech_Careers_Hotel.package", "label": "Hotel"},
            {"file_name": "Midnitetech_Careers_HumanResourcesSpecialist.package", "label": "Human Resources Specialist"},
            {"file_name": "Midnitetech_Careers_Hunter.package", "label": "Hunter"},
            {"file_name": "Midnitetech_Careers_ICanBe.package", "label": "I Can Be"},
            {"file_name": "Midnitetech_Careers_IceRoadTrucker.package", "label": "Ice Road Trucker"},
            {"file_name": "Midnitetech_Careers_InteriorDesigner.package", "label": "Interior Designer"},
            {"file_name": "Midnitetech_Careers_IslandElementalOracle.package", "label": "Island Elemental Oracle"},
            {"file_name": "Midnitetech_Careers_Jewelry.package", "label": "Jewelry"},
            {"file_name": "Midnitetech_Careers_Journalism.package", "label": "Journalism"},
            {"file_name": "Midnitetech_Careers_JournalismTeen.package", "label": "Journalism Teen"},
            {"file_name": "Midnitetech_Careers_Lawyer.package", "label": "Lawyer"},
            {"file_name": "Midnitetech_Careers_MakeupArtist.package", "label": "Makeup Artist"},
            {"file_name": "Midnitetech_Careers_ManualLabor.package", "label": "Manual Labor"},
            {"file_name": "Midnitetech_Careers_MausoleumClerk.package", "label": "Mausoleum Clerk"},
            {"file_name": "Midnitetech_Careers_Medical.package", "label": "Medical"},
            {"file_name": "Midnitetech_Careers_Meteorology.package", "label": "Meteorology"},
            {"file_name": "Midnitetech_Careers_Model.package", "label": "Model"},
            {"file_name": "Midnitetech_Careers_Monarchy.package", "label": "Monarchy"},
            {"file_name": "Midnitetech_Careers_Mortician.package", "label": "Mortician"},
            {"file_name": "Midnitetech_Careers_Musician.package", "label": "Musician"},
            {"file_name": "Midnitetech_Careers_MusicProduction.package", "label": "Music Production"},
            {"file_name": "Midnitetech_Careers_NectarMaker.package", "label": "Nectar Maker"},
            {"file_name": "Midnitetech_Careers_Nightclub.package", "label": "Nightclub"},
            {"file_name": "Midnitetech_Careers_Nursing.package", "label": "Nursing"},
            {"file_name": "Midnitetech_Careers_Oceanography.package", "label": "Oceanography"},
            {"file_name": "Midnitetech_Careers_OceanographyTeen.package", "label": "Oceanography Teen"},
            {"file_name": "Midnitetech_Careers_Optometrist.package", "label": "Optometrist"},
            {"file_name": "Midnitetech_Careers_Paranormal.package", "label": "Paranormal"},
            {"file_name": "Midnitetech_Careers_ParttimeBeachJobsPack.package", "label": "Part-Time Beach Jobs Pack"},
            {"file_name": "Midnitetech_Careers_Photography.package", "label": "Photography"},
            {"file_name": "Midnitetech_Careers_Politics.package", "label": "Politics"},
            {"file_name": "Midnitetech_Careers_PoliticsTeen.package", "label": "Politics Teen"},
            {"file_name": "Midnitetech_Careers_PrivateChef.package", "label": "Private Chef"},
            {"file_name": "Midnitetech_Careers_PrivateInvestigator.package", "label": "Private Investigator"},
            {"file_name": "Midnitetech_Careers_PrivateTutoring.package", "label": "Private Tutoring"},
            {"file_name": "Midnitetech_Careers_Production.package", "label": "Production"},
            {"file_name": "Midnitetech_Careers_Psychic.package", "label": "Psychic"},
            {"file_name": "Midnitetech_Careers_Psychologist.package", "label": "Psychologist"},
            {"file_name": "Midnitetech_Careers_Publicist.package", "label": "Publicist"},
            {"file_name": "Midnitetech_Careers_Robber.package", "label": "Robber"},
            {"file_name": "Midnitetech_Careers_Slacker.package", "label": "Slacker"},
            {"file_name": "Midnitetech_Careers_SpaReceptionist.package", "label": "Spa Receptionist"},
            {"file_name": "Midnitetech_Careers_SpaSpecialist.package", "label": "Spa Specialist"},
            {"file_name": "Midnitetech_Careers_SportsAgent.package", "label": "Sports Agent"},
            {"file_name": "Midnitetech_Careers_SubwayMaintenance.package", "label": "Subway Maintenance"},
            {"file_name": "Midnitetech_Careers_Swindler.package", "label": "Swindler"},
            {"file_name": "Midnitetech_Careers_Tailoring.package", "label": "Tailoring"},
            {"file_name": "Midnitetech_Careers_TalkShowHost.package", "label": "Talk Show Host"},
            {"file_name": "Midnitetech_Careers_TrustFund.package", "label": "Trust Fund"},
            {"file_name": "Midnitetech_Careers_Veterinary.package", "label": "Veterinary"},
            {"file_name": "Midnitetech_Careers_WelfareRecipient.package", "label": "Welfare Recipient"},
            {"file_name": "Midnitetech_Careers_WinterfestTemp.package", "label": "Winterfest Temp"},
            {"file_name": "Midnitetech_Careers_Witchcraft.package", "label": "Witchcraft"},
            {"file_name": "Midnitetech_Careers_Xtreme.package", "label": "Xtreme"},
            {"file_name": "Objectives.package", "label": "Objectives (공용 목표 패키지)"},
        ],
        "links": [
            ("Patreon (공식)", "Career Mega Pack | midnitetech", "https://www.patreon.com/midnitetech/posts/sims-4-career-67126547"),
            ("Patreon 채널", "midnitetech Official Patreon", "https://www.patreon.com/midnitetech"),
        ]
    },
    {
        "keywords": [
            "midnitetech_oddjobs_merged.package",
            "midnitetech_oddjobs_merged.zip",
            "midnitetech_oddjobs_merged",
            "oddjobs_merged",
            "odd-jobs-collection",
            "odd jobs collection",
            "odd_jobs_collection",
        ],
        "name": "Odd Jobs Collection",
        "creator": "midnitetech",
        "mod_title": "Odd Jobs Collection",
        "override_mod_title": True,
        "version": "2025.08.04",
        "links": [
            ("CurseForge (공식)", "Odd Jobs Collection | midnitetech", "https://www.curseforge.com/sims4/mods/odd-jobs-collection"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_auto_bar_food_ordering.package",
            "deadlystingnyc_auto_bar_food_ordering.ts4script",
            "deadlystingnyc_auto_bar_food_ordering",
            "auto_bar_food_ordering",
            "auto-bar-food-ordering",
            "auto bar food ordering",
        ],
        "name": "Auto Bar Food Ordering",
        "creator": "deadlystingnyc",
        "mod_title": "Auto Bar Food Ordering",
        "override_mod_title": True,
        "version": "1.1",
        "links": [
            ("CurseForge (공식)", "Auto Bar Food Ordering | deadlystingnyc", "https://www.curseforge.com/sims4/mods/auto-bar-food-ordering"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_auto_makeup.package",
            "deadlystingnyc_auto_makeup.ts4script",
            "deadlystingnyc_auto_makeup",
            "auto_makeup",
            "auto-makeup",
            "auto makeup",
        ],
        "name": "Auto Makeup",
        "creator": "deadlystingnyc",
        "mod_title": "Auto Makeup",
        "override_mod_title": True,
        "version": "1.8",
        "links": [
            ("CurseForge (공식)", "Auto Makeup | deadlystingnyc", "https://www.curseforge.com/sims4/mods/auto-makeup"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_get_up_and_go.ts4script",
            "deadlystingnyc_get_up_and_go",
            "get_up_and_go",
            "get-up-and-go",
            "get up and go",
        ],
        "name": "Get Up And Go",
        "creator": "deadlystingnyc",
        "mod_title": "Get Up And Go",
        "override_mod_title": True,
        "version": "1.5",
        "links": [
            ("CurseForge (공식)", "Get Up And Go | deadlystingnyc", "https://www.curseforge.com/sims4/mods/get-up-and-go"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_hair_control.package",
            "deadlystingnyc_hair_control.ts4script",
            "deadlystingnyc_hair_control",
            "hair_control",
            "hair-control",
            "hair control",
        ],
        "name": "Hair Control",
        "creator": "deadlystingnyc",
        "mod_title": "Hair Control",
        "override_mod_title": True,
        "version": "1.7",
        "links": [
            ("CurseForge (공식)", "Hair Control | deadlystingnyc", "https://www.curseforge.com/sims4/mods/hair-control"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_hide_lashes.ts4script",
            "deadlystingnyc_hide_lashes",
            "hide_lashes",
            "hide-lashes",
            "hide lashes",
        ],
        "name": "Hide Lashes",
        "creator": "deadlystingnyc",
        "mod_title": "Hide Lashes",
        "override_mod_title": True,
        "version": "1.1",
        "links": [
            ("CurseForge (공식)", "Hide Lashes | deadlystingnyc", "https://www.curseforge.com/sims4/mods/hide-lashes"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_no_death_calls.ts4script",
            "deadlystingnyc_no_death_calls",
            "no_death_calls",
            "no-death-calls",
            "no death calls",
        ],
        "name": "No Death Calls",
        "creator": "deadlystingnyc",
        "mod_title": "No Death Calls",
        "override_mod_title": True,
        "version": "1.0",
        "links": [
            ("CurseForge (공식)", "No Death Calls | deadlystingnyc", "https://www.curseforge.com/sims4/mods/no-death-calls"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_outfit_control.package",
            "deadlystingnyc_outfit_control.ts4script",
            "deadlystingnyc_outfit_control",
            "outfit_control",
            "outfit-control",
            "outfit control",
        ],
        "name": "Outfit Control",
        "creator": "deadlystingnyc",
        "mod_title": "Outfit Control",
        "override_mod_title": True,
        "version": "1.6",
        "links": [
            ("CurseForge (공식)", "Outfit Control | deadlystingnyc", "https://www.curseforge.com/sims4/mods/outfit-control"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_put_away_leftovers.ts4script",
            "deadlystingnyc_put_away_leftovers",
            "put_away_leftovers",
            "put-away-leftovers",
            "put away leftovers",
        ],
        "name": "Put Away Leftovers",
        "creator": "deadlystingnyc",
        "mod_title": "Put Away Leftovers",
        "override_mod_title": True,
        "version": "1.5",
        "links": [
            ("CurseForge (공식)", "Put Away Leftovers | deadlystingnyc", "https://www.curseforge.com/sims4/mods/put-away-leftovers"),
        ]
    },
    {
        "keywords": [
            "deadlystingnyc_werewolf_form_fix.ts4script",
            "deadlystingnyc_werewolf_form_fix",
            "werewolf_form_fix",
            "werewolf-form-fix",
            "werewolf form fix",
        ],
        "name": "Werewolf Form Fix",
        "creator": "deadlystingnyc",
        "mod_title": "Werewolf Form Fix",
        "override_mod_title": True,
        "version": "1.0",
        "links": [
            ("CurseForge (공식)", "Werewolf Form Fix | deadlystingnyc", "https://www.curseforge.com/sims4/mods/werewolf-form-fix"),
        ]
    },
    {
        "keywords": [
            "andrew_poseplayer.package",
            "andrew_poseplayer.ts4script",
            "andrew_poseplayer",
            "poseplayer",
            "pose_player",
            "pose-player",
            "pose player",
        ],
        "name": "Pose Player",
        "creator": "andrew",
        "mod_title": "Pose Player",
        "override_mod_title": True,
        "version": "2023.03.19",
        "links": [
            ("Google Drive (공식)", "Pose Player | andrew", "https://drive.google.com/file/d/1gx5daDMNVo3_Ua1l2i6addS8TDOCPRMR/view?usp=sharing"),
            ("Sims 4 Studio (공식)", "Pose Player | andrew", "https://sims4studio.com/thread/2617/andrews-studio"),
        ]
    },
    {
        "keywords": [
            "injection_messy_relationships.package",
            "messy relationships mod.package",
            "messy relationships v2.package",
            "messy_relationships",
            "messy-relationships",
            "messy relationships",
        ],
        "name": "Messy Relationships",
        "creator": "WICKED PIXXEL",
        "mod_title": "Messy Relationships",
        "override_mod_title": True,
        "version": "v2",
        "links": [
            ("Patreon (공식)", "Messy Relationships | WICKED PIXXEL", "https://www.patreon.com/wickedpixxel/posts/messy-v2-145220017"),
        ]
    },
    {
        "keywords": [
            "js_playableharp.ts4script",
            "js_playableharp_object_golden.package",
            "js_playableharp_object_wooden.package",
            "js_playableharp_skill.package",
            "js_playableharp",
            "playableharp",
            "playable_harp",
            "playable-harp",
            "playable harp",
        ],
        "name": "Playable Harp",
        "creator": "JaneSimsten",
        "mod_title": "Playable Harp",
        "override_mod_title": True,
        "version": "1.5",
        "links": [
            ("CurseForge (공식)", "Playable Harp | JaneSimsten", "https://www.curseforge.com/sims4/mods/playable-harp"),
        ]
    },
    {
        "keywords": [
            "frequentlybasic_reconcileovertext_remake.package",
            "frequentlybasic_reconcileovertext_remake",
            "reconcileovertext_remake",
            "reconcile-over-text-remake",
            "reconcile over text remake",
        ],
        "name": "Reconcile over Text Remake",
        "creator": "FrequentlyBasic",
        "mod_title": "Reconcile over Text Remake",
        "override_mod_title": True,
        "version": "2025.11.22",
        "links": [
            ("CurseForge (공식)", "Reconcile over Text Remake | FrequentlyBasic", "https://www.curseforge.com/sims4/mods/reconcile-over-text-remake"),
        ]
    },
    {
        "keywords": [
            "lorea_incomingphonecallsbyrelationship.package",
            "lorea_incomingphonecallsbyrelationship",
            "incomingphonecallsbyrelationship",
            "incoming-phone-calls-and-texts-by-relationship-level",
            "incoming phone calls and texts by relationship level and type",
            "incoming phone calls by relationship",
        ],
        "name": "Incoming Phone Calls and Texts by Relationship Level and Type",
        "creator": "Lorea",
        "mod_title": "Incoming Phone Calls and Texts by Relationship Level and Type",
        "override_mod_title": True,
        "version": "2026.10.31",
        "links": [
            ("CurseForge (공식)", "Incoming Phone Calls and Texts by Relationship Level and Type | Lorea", "https://www.curseforge.com/sims4/mods/incoming-phone-calls-and-texts-by-relationship-level"),
        ]
    },
    {
        "keywords": [
            "modfoundry_schedulemod.package",
            "modfoundry_schedulemod.ts4script",
            "modfoundry_schedulemod",
            "mf_schedulemod",
            "schedulemod",
            "schedule-mod",
            "schedule mod",
        ],
        "name": "Schedule Mod",
        "creator": "ModFoundry",
        "mod_title": "Schedule Mod",
        "override_mod_title": True,
        "version": "0.3.3",
        "links": [
            ("CurseForge (공식)", "Schedule Mod | ModFoundry", "https://www.curseforge.com/sims4/mods/schedule-mod"),
        ]
    },
    {
        "keywords": [
            "szemoka_meetingnewsiblingswillchangerelationship.package",
            "szemoka_meetingnewsiblingswillchangerelationship",
            "meetingnewsiblingswillchangerelationship",
            "meeting-new-siblings-will-change-relationship",
            "meeting new siblings will change relationship",
        ],
        "name": "Meeting new siblings will change relationship",
        "creator": "Szemoka",
        "mod_title": "Meeting new siblings will change relationship",
        "override_mod_title": True,
        "version": "2025.03.12",
        "links": [
            ("ModTheSims (공식)", "Meeting new siblings will change relationship | Szemoka", "https://modthesims.info/d/641862/meeting-new-siblings-will-change-relationship.html"),
        ]
    },
    {
        "keywords": [
            "sims4_pretendard_font_override_v5_fix.package",
            "sims4_pretendard_font_override",
            "pretendard_font_override",
            "pretendard-font-override",
            "pretendard font override",
        ],
        "name": "Pretendard Font Override",
        "creator": "로데",
        "mod_title": "Pretendard Font Override",
        "override_mod_title": True,
        "version": "v5",
        "links": [
            ("네이버 블로그 (무료)", "Pretendard Font Override | 로데", "https://blog.naver.com/simrode/224440791272"),
        ]
    },
    {
        "keywords": [
            "mizoreyukii_scarlet_simcityloans.package",
            "mizoreyukii_scarlet_simcityloans.ts4script",
            "mizoreyukii_scarlet_simcityloans",
            "scarlet_simcityloans",
            "simcityloans",
            "simcity_loans",
            "simcity-loans",
            "simcity loans",
        ],
        "name": "SimCity Loans",
        "creator": "MizoreYukii",
        "mod_title": "SimCity Loans",
        "override_mod_title": True,
        "version": "2.0",
        "links": [
            ("Patreon (공식)", "SimCity Loans | MizoreYukii", "https://www.patreon.com/MizoreYukii/posts/mod-simcity-2-0-48521567"),
        ]
    },
    {
        "keywords": [
            "unspoilable_fizz_drink.package",
            "unspoilable coffee.package",
            "unspoilable bar drinks.package",
            "unspoilable tray drinks.package",
            "unspoilable toddler drinks.package",
            "unspoilable water.package",
            "unspoilable bar drinks dlcs update.package",
            "unspoilable_drinks",
            "unspoilable-drinks",
            "unspoilable drinks",
        ],
        "name": "Unspoilable Drinks",
        "creator": "Nukaccino",
        "mod_title": "Unspoilable Drinks",
        "override_mod_title": True,
        "version": "2021.05.07",
        "requires_option_modal": True,
        "option_modal_prompt": "기본 패키지(통합팩 또는 단독 버전)를 선택하고, 필요한 추가 애드온(탄산음료 / DLC 바 음료 확장)을 함께 선택해 설치해 주세요.",
        "option_presets": [
            {
                "file_name": "Unspoilable_drinks.rar",
                "label": "Unspoilable_drinks (통합 메인팩 · 물/커피/유아/바/쟁반 음료 5종)",
                "description": "Unspoilable water / coffee / toddler / bar / tray drinks.package (5개 포함)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=2001480",
                "member_files": [
                    "Unspoilable water.package",
                    "Unspoilable toddler drinks.package",
                    "Unspoilable bar drinks.package",
                ],
            },
            {
                "file_name": "Unspoilable_coffee.rar",
                "label": "Unspoilable_coffee (커피 단독 버전)",
                "description": "Unspoilable coffee.package (1개)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=2001482",
                "match_tokens": ["unspoilable coffee.package"],
                "exclude_tokens": [
                    "unspoilable water.package",
                    "unspoilable toddler drinks.package",
                    "unspoilable bar drinks.package",
                    "unspoilable tray drinks.package",
                ],
            },
            {
                "file_name": "Unspoilable_tray_drinks (backyard stuff dlc).rar",
                "label": "Unspoilable_tray_drinks (마당 꾸미기 DLC 쟁반 음료 단독 버전)",
                "description": "Unspoilable tray drinks.package (1개)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=1929748",
                "match_tokens": ["unspoilable tray drinks.package"],
                "exclude_tokens": [
                    "unspoilable water.package",
                    "unspoilable toddler drinks.package",
                    "unspoilable bar drinks.package",
                    "unspoilable coffee.package",
                ],
            },
        ],
        "optional_addons": [
            {
                "file_name": "Unspoilable_Fizz_drink.rar",
                "label": "Unspoilable_Fizz_drink (탄산음료 추가팩 · 선택)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=2013696",
                "member_files": ["Unspoilable_Fizz_drink.package"],
            },
            {
                "file_name": "Unspoilable_bar_drinks_DLCs_update.rar",
                "label": "Unspoilable_bar_drinks_DLCs_update (DLC 바 음료 확장판 · 선택)",
                "download_url": "https://chii.modthesims.info/getfile.php?file=1961069",
                "member_files": ["Unspoilable bar drinks DLCs update.package"],
            },
        ],
        "links": [
            ("ModTheSims (공식)", "Unspoilable Drinks | Nukaccino", "https://modthesims.info/d/641778/unspoilable-drinks.html"),
        ]
    },
    {
        "keywords": [
            "no sad holiday moodlet.package",
            "no sad holiday moodlet",
            "no_sad_holiday_moodlet",
            "no-more-awful-holiday-sad-moodlet",
            "no more awful holiday sad moodlet",
            "awful holiday sad moodlet",
        ],
        "name": "No more \"awful holiday\" sad moodlet",
        "creator": "Sigma1202",
        "mod_title": "No more \"awful holiday\" sad moodlet",
        "override_mod_title": True,
        "version": "2019.07.24",
        "links": [
            ("ModTheSims (공식)", "No more \"awful holiday\" sad moodlet | Sigma1202", "https://modthesims.info/d/630589/no-more-quot-awful-holiday-quot-sad-moodlet.html"),
        ]
    },
    {
        "keywords": [
            "sims4me_updatedbravesims_doorknocknotification.package",
            "sims4me_updatedbravesims_doorknocknotification",
            "doorknocknotification",
            "door-knock-notification",
            "door knock notification",
        ],
        "name": "Door Knock Notification",
        "creator": "sims4me",
        "mod_title": "Door Knock Notification",
        "override_mod_title": True,
        "version": "2025.08.31",
        "links": [
            ("CurseForge (공식)", "Door Knock Notification | sims4me", "https://www.curseforge.com/sims4/mods/door-knock-notification"),
        ]
    },
    {
        "keywords": [
            "zero_gf_jobcallsreworked.package",
            "zero_gf_jobcallsreworked",
            "jobcallsreworked",
            "reworked_career_offerings",
            "reworked-career-offerings",
            "reworked career offerings",
        ],
        "name": "Reworked Career Offerings",
        "creator": "Zero",
        "mod_title": "Reworked Career Offerings",
        "override_mod_title": True,
        "version": "2021.02.01",
        "links": [
            ("Patreon (공식)", "Reworked Career Offerings | Zero", "https://www.patreon.com/zer0_Mods_/posts/gf-reworked-46948494"),
        ]
    },
    {
        "keywords": [
            "simsiphone2_1.package",
            "simsiphone2.package",
            "simsiphone2_1",
            "simsiphone2",
            "simsiphone-2",
            "simsiphone 2",
        ],
        "name": "SimsiPhone 2",
        "creator": "Simsiboy",
        "mod_title": "SimsiPhone 2",
        "override_mod_title": True,
        "version": "v2.1",
        "requires_option_modal": True,
        "option_modal_prompt": "동일 게시글에 구버전(v2.0)과 최신 버전(v2.1) 파일이 함께 올라와 있습니다. 충돌 방지를 위해 1개만 선택해 설치해 주세요. (v2.1 권장)",
        "option_presets": [
            {
                "file_name": "SimsiPhone2_1.package",
                "label": "SimsiPhone2_1 (v2.1 최신 버전 · 권장)",
                "description": "SimsiPhone2_1.package (2025.04.16 업데이트 최신본)",
            },
            {
                "file_name": "SimsiPhone2.package",
                "label": "SimsiPhone2 (v2.0 이전 버전)",
                "description": "SimsiPhone2.package (2025.02.10 초기 배포본)",
            },
        ],
        "links": [
            ("Patreon (공식)", "SimsiPhone 2 | Simsiboy", "https://www.patreon.com/Simsiboy/posts/simsiphone-2-121866020"),
        ]
    },
    {
        "keywords": [
            "vellasim  - cas bg - aelia autumn - burnt orange.package",
            "vellasim  - cas bg - aelia autumn - chocolate.package",
            "vellasim  - cas bg - aelia autumn - dark teal.package",
            "vellasim  - cas bg - aelia autumn - denim.package",
            "vellasim  - cas bg - aelia autumn - desat purple.package",
            "vellasim  - cas bg - aelia autumn - emerald.package",
            "vellasim  - cas bg - aelia autumn - forest.package",
            "vellasim  - cas bg - aelia autumn - gold.package",
            "vellasim  - cas bg - aelia autumn - indigo.package",
            "vellasim  - cas bg - aelia autumn - magenta.package",
            "vellasim  - cas bg - aelia autumn - mauve.package",
            "vellasim  - cas bg - aelia autumn - olive.package",
            "vellasim  - cas bg - aelia autumn - plum.package",
            "vellasim  - cas bg - aelia autumn - purple haze.package",
            "vellasim  - cas bg - aelia autumn - rose.package",
            "vellasim  - cas bg - aelia autumn - royal blue.package",
            "vellasim  - cas bg - aelia autumn - rust.package",
            "vellasim  - cas bg - aelia autumn - teal.package",
            "vellasim  - cas bg - aelia autumn - tomato.package",
            "vellasim  - cas bg - aelia autumn - yam.package",
            "vellasim  - cas bg - aelia jewels - black plum.package",
            "vellasim  - cas bg - aelia jewels - blackberry.package",
            "vellasim  - cas bg - aelia jewels - botanical.package",
            "vellasim  - cas bg - aelia jewels - boysenberry.package",
            "vellasim  - cas bg - aelia jewels - cayenne.package",
            "vellasim  - cas bg - aelia jewels - charcoal.package",
            "vellasim  - cas bg - aelia jewels - china doll.package",
            "vellasim  - cas bg - aelia jewels - coastal.package",
            "vellasim  - cas bg - aelia jewels - cream.package",
            "vellasim  - cas bg - aelia jewels - deep olive.package",
            "vellasim  - cas bg - aelia jewels - dutch.package",
            "vellasim  - cas bg - aelia jewels - english ivy.package",
            "vellasim  - cas bg - aelia jewels - espresso.package",
            "vellasim  - cas bg - aelia jewels - ginger.package",
            "vellasim  - cas bg - aelia jewels - goldmine.package",
            "vellasim  - cas bg - aelia jewels - mist.package",
            "vellasim  - cas bg - aelia jewels - nightshade.package",
            "vellasim  - cas bg - aelia jewels - orchid.package",
            "vellasim  - cas bg - aelia jewels - pistachio.package",
            "vellasim  - cas bg - aelia jewels - raspberry.package",
            "vellasim  - cas bg - aelia jewels - riptide.package",
            "vellasim  - cas bg - aelia jewels - saffron.package",
            "vellasim  - cas bg - aelia jewels - saltwater.package",
            "vellasim  - cas bg - aelia jewels - savory.package",
            "vellasim  - cas bg - aelia jewels - slate.package",
            "vellasim  - cas bg - aelia jewels - summer skin.package",
            "vellasim  - cas bg - aelia jewels - tourmaline.package",
            "vellasim  - cas bg - aelia jewels - ultraviolet.package",
            "vellasim  - cas bg - aelia retro - apple green.package",
            "vellasim  - cas bg - aelia retro - baby blue.package",
            "vellasim  - cas bg - aelia retro - baby pink.package",
            "vellasim  - cas bg - aelia retro - butter.package",
            "vellasim  - cas bg - aelia retro - coral.package",
            "vellasim  - cas bg - aelia retro - dark mint.package",
            "vellasim  - cas bg - aelia retro - dark pink.package",
            "vellasim  - cas bg - aelia retro - lavender.package",
            "vellasim  - cas bg - aelia retro - lemon yellow.package",
            "vellasim  - cas bg - aelia retro - light orange.package",
            "vellasim  - cas bg - aelia retro - lilac.package",
            "vellasim  - cas bg - aelia retro - mint.package",
            "vellasim  - cas bg - aelia retro - peach.package",
            "vellasim  - cas bg - aelia retro - pumpkin.package",
            "vellasim  - cas bg - aelia retro - retro red.package",
            "vellasim  - cas bg - aelia retro - sage.package",
            "vellasim  - cas bg - aelia retro - tealish blue.package",
            "vellasim  - cas bg - aelia retro - yellow green.package",
            "vellasim  - cas bg - pooklet unnaturals - afterburner 1.0.package",
            "vellasim  - cas bg - pooklet unnaturals - afterburner 2.0.package",
            "vellasim  - cas bg - pooklet unnaturals - atomic.package",
            "vellasim  - cas bg - pooklet unnaturals - blasting agent.package",
            "vellasim  - cas bg - pooklet unnaturals - c-3.package",
            "vellasim  - cas bg - pooklet unnaturals - c-4.package",
            "vellasim  - cas bg - pooklet unnaturals - cannonball.package",
            "vellasim  - cas bg - pooklet unnaturals - combustible.package",
            "vellasim  - cas bg - pooklet unnaturals - detonator.package",
            "vellasim  - cas bg - pooklet unnaturals - firework.package",
            "vellasim  - cas bg - pooklet unnaturals - flammable.package",
            "vellasim  - cas bg - pooklet unnaturals - fluorophlor.package",
            "vellasim  - cas bg - pooklet unnaturals - fulminant.package",
            "vellasim  - cas bg - pooklet unnaturals - hangfire.package",
            "vellasim  - cas bg - pooklet unnaturals - hazardous.package",
            "vellasim  - cas bg - pooklet unnaturals - hmx.package",
            "vellasim  - cas bg - pooklet unnaturals - hydrazine.package",
            "vellasim  - cas bg - pooklet unnaturals - napalm.package",
            "vellasim  - cas bg - pooklet unnaturals - nitroglycerin.package",
            "vellasim  - cas bg - pooklet unnaturals - noxious.package",
            "vellasim  - cas bg - pooklet unnaturals - nuclear.package",
            "vellasim  - cas bg - pooklet unnaturals - pentolite.package",
            "vellasim  - cas bg - pooklet unnaturals - powder cake.package",
            "vellasim  - cas bg - pooklet unnaturals - pyrodex.package",
            "vellasim  - cas bg - pooklet unnaturals - semtex.package",
            "vellasim  - cas bg - pooklet unnaturals - shock wave.package",
            "vellasim  - cas bg - pooklet unnaturals - tetryl.package",
            "vellasim  - cas bg - pooklet unnaturals - time bomb.package",
            "vellasim  - cas bg - pooklet unnaturals - tnt.package",
            "vellasim  - cas bg - pooklet unnaturals - torpedo 1.0.package",
            "vellasim  - cas bg - pooklet unnaturals - torpedo 2.0.package",
            "vellasim  - cas bg - pooklet unnaturals - toxicity.package",
            "vellasim  - cas bg - pooklet unnaturals - unstable.package",
            "vellasim  - cas bg",
            "vellasim - cas bg",
            "vellasim - cas background colors",
            "cas background replacements",
            "cas_background_replacements",
            "cas-background-replacements",
        ],
        "name": "CAS Background replacements",
        "creator": "vellasim",
        "mod_title": "CAS Background replacements",
        "override_mod_title": True,
        "version": "2016.07.26",
        "preferred_archive_name": "vellasim - CAS Background Colors.zip",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "CAS 배경 색상은 게임 내 1개만 적용되므로 선택 다운로드에서 원하는 색상 1개를 선택해 설치하는 것을 권장합니다.",
        "option_presets": [
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 배경 색상 선택 · 권장)",
                "description": "99가지 배경 색상 중 원하는 1개 색상을 골라 다운로드합니다.",
            },
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (99개 파일 모두 다운로드)",
                "description": "vellasim - CAS Background Colors.zip 내부의 배경 색상 .package 파일 99개를 모두 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Burnt Orange.package", "label": "Aelia Autumn - Burnt Orange"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Chocolate.package", "label": "Aelia Autumn - Chocolate"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Dark Teal.package", "label": "Aelia Autumn - Dark Teal"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Denim.package", "label": "Aelia Autumn - Denim"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Desat Purple.package", "label": "Aelia Autumn - Desat Purple"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Emerald.package", "label": "Aelia Autumn - Emerald"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Forest.package", "label": "Aelia Autumn - Forest"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Gold.package", "label": "Aelia Autumn - Gold"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Indigo.package", "label": "Aelia Autumn - Indigo"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Magenta.package", "label": "Aelia Autumn - Magenta"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Mauve.package", "label": "Aelia Autumn - Mauve"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Olive.package", "label": "Aelia Autumn - Olive"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Plum.package", "label": "Aelia Autumn - Plum"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Purple Haze.package", "label": "Aelia Autumn - Purple Haze"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Rose.package", "label": "Aelia Autumn - Rose"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Royal Blue.package", "label": "Aelia Autumn - Royal Blue"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Rust.package", "label": "Aelia Autumn - Rust"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Teal.package", "label": "Aelia Autumn - Teal"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Tomato.package", "label": "Aelia Autumn - Tomato"},
            {"file_name": "vellasim  - CAS BG - Aelia Autumn - Yam.package", "label": "Aelia Autumn - Yam"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Black Plum.package", "label": "Aelia Jewels - Black Plum"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Blackberry.package", "label": "Aelia Jewels - Blackberry"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Botanical.package", "label": "Aelia Jewels - Botanical"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Boysenberry.package", "label": "Aelia Jewels - Boysenberry"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Cayenne.package", "label": "Aelia Jewels - Cayenne"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Charcoal.package", "label": "Aelia Jewels - Charcoal"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - China Doll.package", "label": "Aelia Jewels - China Doll"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Coastal.package", "label": "Aelia Jewels - Coastal"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Cream.package", "label": "Aelia Jewels - Cream"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Deep Olive.package", "label": "Aelia Jewels - Deep Olive"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Dutch.package", "label": "Aelia Jewels - Dutch"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - English Ivy.package", "label": "Aelia Jewels - English Ivy"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Espresso.package", "label": "Aelia Jewels - Espresso"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Ginger.package", "label": "Aelia Jewels - Ginger"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Goldmine.package", "label": "Aelia Jewels - Goldmine"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Mist.package", "label": "Aelia Jewels - Mist"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Nightshade.package", "label": "Aelia Jewels - Nightshade"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Orchid.package", "label": "Aelia Jewels - Orchid"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Pistachio.package", "label": "Aelia Jewels - Pistachio"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Raspberry.package", "label": "Aelia Jewels - Raspberry"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Riptide.package", "label": "Aelia Jewels - Riptide"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Saffron.package", "label": "Aelia Jewels - Saffron"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Saltwater.package", "label": "Aelia Jewels - Saltwater"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Savory.package", "label": "Aelia Jewels - Savory"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Slate.package", "label": "Aelia Jewels - Slate"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Summer Skin.package", "label": "Aelia Jewels - Summer Skin"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Tourmaline.package", "label": "Aelia Jewels - Tourmaline"},
            {"file_name": "vellasim  - CAS BG - Aelia Jewels - Ultraviolet.package", "label": "Aelia Jewels - Ultraviolet"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Apple Green.package", "label": "Aelia Retro - Apple Green"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Baby Blue.package", "label": "Aelia Retro - Baby Blue"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Baby Pink.package", "label": "Aelia Retro - Baby Pink"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Butter.package", "label": "Aelia Retro - Butter"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Coral.package", "label": "Aelia Retro - Coral"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Dark Mint.package", "label": "Aelia Retro - Dark Mint"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Dark Pink.package", "label": "Aelia Retro - Dark Pink"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Lavender.package", "label": "Aelia Retro - Lavender"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Lemon Yellow.package", "label": "Aelia Retro - Lemon Yellow"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Light Orange.package", "label": "Aelia Retro - Light Orange"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Lilac.package", "label": "Aelia Retro - Lilac"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Mint.package", "label": "Aelia Retro - Mint"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Peach.package", "label": "Aelia Retro - Peach"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Pumpkin.package", "label": "Aelia Retro - Pumpkin"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Retro Red.package", "label": "Aelia Retro - Retro Red"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Sage.package", "label": "Aelia Retro - Sage"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Tealish Blue.package", "label": "Aelia Retro - Tealish Blue"},
            {"file_name": "vellasim  - CAS BG - Aelia Retro - Yellow Green.package", "label": "Aelia Retro - Yellow Green"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Afterburner 1.0.package", "label": "Pooklet Unnaturals - Afterburner 1.0"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Afterburner 2.0.package", "label": "Pooklet Unnaturals - Afterburner 2.0"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Atomic.package", "label": "Pooklet Unnaturals - Atomic"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Blasting Agent.package", "label": "Pooklet Unnaturals - Blasting Agent"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - C-3.package", "label": "Pooklet Unnaturals - C-3"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - C-4.package", "label": "Pooklet Unnaturals - C-4"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Cannonball.package", "label": "Pooklet Unnaturals - Cannonball"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Combustible.package", "label": "Pooklet Unnaturals - Combustible"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Detonator.package", "label": "Pooklet Unnaturals - Detonator"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Firework.package", "label": "Pooklet Unnaturals - Firework"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Flammable.package", "label": "Pooklet Unnaturals - Flammable"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Fluorophlor.package", "label": "Pooklet Unnaturals - Fluorophlor"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Fulminant.package", "label": "Pooklet Unnaturals - Fulminant"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Hangfire.package", "label": "Pooklet Unnaturals - Hangfire"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Hazardous.package", "label": "Pooklet Unnaturals - Hazardous"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - HMX.package", "label": "Pooklet Unnaturals - HMX"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Hydrazine.package", "label": "Pooklet Unnaturals - Hydrazine"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Napalm.package", "label": "Pooklet Unnaturals - Napalm"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Nitroglycerin.package", "label": "Pooklet Unnaturals - Nitroglycerin"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Noxious.package", "label": "Pooklet Unnaturals - Noxious"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Nuclear.package", "label": "Pooklet Unnaturals - Nuclear"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Pentolite.package", "label": "Pooklet Unnaturals - Pentolite"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Powder Cake.package", "label": "Pooklet Unnaturals - Powder Cake"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Pyrodex.package", "label": "Pooklet Unnaturals - Pyrodex"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Semtex.package", "label": "Pooklet Unnaturals - Semtex"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Shock Wave.package", "label": "Pooklet Unnaturals - Shock Wave"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Tetryl.package", "label": "Pooklet Unnaturals - Tetryl"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Time Bomb.package", "label": "Pooklet Unnaturals - Time Bomb"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - TNT.package", "label": "Pooklet Unnaturals - TNT"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Torpedo 1.0.package", "label": "Pooklet Unnaturals - Torpedo 1.0"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Torpedo 2.0.package", "label": "Pooklet Unnaturals - Torpedo 2.0"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Toxicity.package", "label": "Pooklet Unnaturals - Toxicity"},
            {"file_name": "vellasim  - CAS BG - Pooklet Unnaturals - Unstable.package", "label": "Pooklet Unnaturals - Unstable"},
        ],
        "links": [
            ("MediaFire (공식)", "CAS Background replacements | vellasim", "https://www.mediafire.com/?146jf6qlact9cs8"),
            ("Tumblr (공식)", "CAS Background replacements | vellasim", "https://vellasim.tumblr.com/post/119306971351/heres-a-nifty-little-gift-for-you-a-sort-of-s2"),
        ]
    },
    {
        "keywords": [
            "blob_remover.package",
            "blob_remover",
            "blob-remover",
            "blob remover",
        ],
        "name": "Blob Remover",
        "creator": "",
        "hide_creator": True,
        "mod_title": "Blob Remover",
        "override_mod_title": True,
        "version": "2016.07.26",
        "preferred_archive_name": "vellasim - CAS Background Colors.zip",
        "only_include_names": ["blob_remover.package"],
        "links": [
            ("MediaFire (공식)", "Blob Remover", "https://www.mediafire.com/?146jf6qlact9cs8"),
            ("Tumblr (공식)", "Blob Remover", "https://vellasim.tumblr.com/post/119306971351/heres-a-nifty-little-gift-for-you-a-sort-of-s2"),
        ]
    },
    # ==========================================================================
    # WickedWhims 공식 인기 애니메이션 크리에이터 카탈로그
    # ==========================================================================
    {
        "keywords": ["greynaya_ww", "greynaya ww", "greynaya_anim", "greynaya anim", "greynaya_animations", "greynaya animations", "ww_greynaya", "ww greynaya"],
        "ww_creator_aliases": ["greynaya"],
        "name": "GreyNaya (WW Animations)",
        "creator": "GreyNaya",
        "mod_title": "GreyNaya WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "GreyNaya | Patreon", "https://www.patreon.com/greynaya"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["lupobianco_ww", "lupobianco ww", "lupobianco_anim", "lupobianco anim", "lupobianco_animations", "lupobianco animations", "ww_lupobianco", "ww lupobianco"],
        "ww_creator_aliases": ["lupobianco"],
        "name": "Lupobianco (WW Animations)",
        "creator": "Lupobianco",
        "mod_title": "Lupobianco WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Lupobianco | Patreon", "https://www.patreon.com/lupobianco"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["mike24_ww", "mike24 ww", "mike24_anim", "mike24 anim", "mike24_animations", "mike24 animations", "ww_mike24", "ww mike24"],
        "ww_creator_aliases": ["mike24"],
        "name": "Mike24 (WW Animations)",
        "creator": "Mike24",
        "mod_title": "Mike24 WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Mike24 | Patreon", "https://www.patreon.com/mike24"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["motherlode_ww", "motherlode ww", "motherlode_anim", "motherlode anim", "motherlode_animations", "motherlode animations", "ww_motherlode", "ww motherlode"],
        "ww_creator_aliases": ["motherlode"],
        "name": "Motherlode (WW Animations)",
        "creator": "Motherlode",
        "mod_title": "Motherlode WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Motherlode | Patreon", "https://www.patreon.com/motherlode"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["oolala_ww", "oolala ww", "oolala_anim", "oolala anim", "oolala_animations", "oolala animations", "oolalaworld", "ww_oolala", "ww oolala"],
        "ww_creator_aliases": ["oolala", "oolalaworld"],
        "name": "OOLALA (WW Animations)",
        "creator": "OOLALA",
        "mod_title": "OOLALA WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "OOLALAWORLD | Patreon", "https://www.patreon.com/oolalaworld"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["wildguy_ww", "wildguy ww", "wildguy_anim", "wildguy anim", "wildguy_animations", "wildguy animations", "ww_wildguy", "ww wildguy"],
        "ww_creator_aliases": ["wildguy"],
        "name": "WildGuy (WW Animations)",
        "creator": "WildGuy",
        "mod_title": "WildGuy WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "WildGuy | Patreon", "https://www.patreon.com/wild_guy"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["yrsa_ww", "yrsa ww", "yrsa_anim", "yrsa anim", "yrsa_animations", "yrsa animations", "ww_yrsa", "ww yrsa"],
        "ww_creator_aliases": ["yrsa"],
        "name": "Yrsa (WW Animations)",
        "creator": "Yrsa",
        "mod_title": "Yrsa WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Yrsa | Patreon", "https://www.patreon.com/yrsa_sims"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["noirdarksims_ww", "noirdarksims ww", "noirdarksims_anim", "noirdarksims anim", "noirdarksims_animations", "noirdarksims animations", "ww_noirdarksims", "ww noirdarksims"],
        "ww_creator_aliases": ["noirdarksims"],
        "name": "NoirDarkSims (WW Animations)",
        "creator": "NoirDarkSims",
        "mod_title": "NoirDarkSims WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "NoirDarkSims | Patreon", "https://www.patreon.com/noirdarksims"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["zorak_ww", "zorak ww", "zorak_anim", "zorak anim", "zorak_animations", "zorak animations", "ww_zorak", "ww zorak"],
        "ww_creator_aliases": ["zorak"],
        "name": "Zorak (WW Animations)",
        "creator": "Zorak",
        "mod_title": "Zorak WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Zorak | Patreon", "https://www.patreon.com/Zorak_"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["khlas_ww", "khlas ww", "khlas_anim", "khlas anim", "khlas_animations", "khlas animations", "ww_khlas", "ww khlas"],
        "ww_creator_aliases": ["khlas"],
        "name": "Khlas (WW Animations)",
        "creator": "Khlas",
        "mod_title": "Khlas WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Khlas | Patreon", "https://www.patreon.com/khlas"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": [
            "ww_cherrypie_bondage_animation.package",
            "ww_cherrypie_animation_lunar.package",
            "ww_cherrypie_bondage_animation",
            "ww_cherrypie_animation_lunar",
            "ww_cherrypie",
            "ww cherrypie",
            "ww_cherry_pie",
            "cherrypie_ww",
            "cherrypie ww",
            "cherry_pie_ww",
            "cherry_pie ww",
            "cherrypie_anim",
            "cherrypie anim",
            "cherry_pie_anim",
            "cherry_pie anim",
            "cherrypie_animations",
            "cherrypie animations",
            "cherry_pie_animations",
            "cherry_pie animations",
            "9562-sims-4-cherry_pie-animation",
            "cherrypie",
            "cherry_pie",
            "ww animation - cherrypie",
        ],
        "ww_creator_aliases": ["cherrypie", "cherry_pie"],
        "name": "WW Animation - CherryPie",
        "creator": "CherryPie",
        "mod_title": "WW Animation - CherryPie",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2019.11.05",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 2개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (2개 파일 모두 다운로드)",
                "description": "WW_CherryPie_Bondage_Animation, WW_CherryPie_Animation_Lunar 2개를 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "아래 2개 애니메이션 파일 중 원하는 항목을 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {
                "file_name": "WW_CherryPie_Bondage_Animation.package",
                "label": "WW_CherryPie_Bondage_Animation",
            },
            {
                "file_name": "WW_CherryPie_Animation_Lunar.package",
                "label": "WW_CherryPie_Animation_Lunar",
            },
        ],
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4] Cherry_Pie Animation | CherryPie",
                "https://www.loverslab.com/files/file/9562-sims-4-cherry_pie-animation/",
            ),
            (
                "Patreon (공식)",
                "CherryPie | Patreon",
                "https://www.patreon.com/CherryPie1",
            ),
        ],
    },
    {
        "keywords": ["mia_ww", "mia ww", "mia_anim", "mia anim", "mia_animations", "mia animations", "ww_mia", "ww mia"],
        "ww_creator_aliases": ["mia"],
        "name": "Mia (WW Animations)",
        "creator": "Mia",
        "mod_title": "Mia WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Mia | Patreon", "https://www.patreon.com/miasimss"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": ["belo_ww", "belo ww", "belo_anim", "belo anim", "belo_animations", "belo animations", "ww_belo", "ww belo"],
        "ww_creator_aliases": ["belo"],
        "name": "Belo (WW Animations)",
        "creator": "Belo",
        "mod_title": "Belo WW Animations",
        "is_ww_animation": True,
        "version": "",
        "links": [
            ("Patreon (공식)", "Belo | Patreon", "https://www.patreon.com/Belo_"),
            ("Wicked.cc (공식)", "WickedWhims Animations | Wicked.cc", "https://wicked.cc/")
        ]
    },
    {
        "keywords": [
            "ww_0nizu_animations.package",
            "ww_0nizu_group_animations.package",
            "ww_0nizu_specialgift_animations.package",
            "ww_0nizu_animations",
            "ww_0nizu_group_animations",
            "ww_0nizu_specialgift_animations",
            "ww_0nizu",
            "0nizu_animations",
            "0nizu animations",
            "0nizu-animations-for-wickedwhims",
            "ww animation - 0nizu",
        ],
        "ww_creator_aliases": ["0nizu"],
        "name": "WW Animation - 0nizu",
        "creator": "0nizu",
        "mod_title": "WW Animation - 0nizu",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.10.11",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 3개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (3개 파일 모두 다운로드)",
                "description": "WW_0nizu_Animations, WW_0nizu_Group_Animations, WW_0nizu_SpecialGift_Animations 3개를 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "아래 3개 애니메이션 파일 중 원하는 항목을 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {
                "file_name": "WW_0nizu_Animations.package",
                "label": "WW_0nizu_Animations",
            },
            {
                "file_name": "WW_0nizu_Group_Animations.package",
                "label": "WW_0nizu_Group_Animations",
            },
            {
                "file_name": "WW_0nizu_SpecialGift_Animations.package",
                "label": "WW_0nizu_SpecialGift_Animations",
            },
        ],
        "links": [
            (
                "Wicked.cc (공식)",
                "0nizu Animations for WickedWhims - WickedCC",
                "https://wicked.cc/animations/0nizu/0nizu-animations-for-wickedwhims/",
            )
        ],
    },
    {
        "keywords": [
            "ww_0zzzy_animation.package",
            "ww_0zzzy_animation.zip",
            "ww_0zzzy_animation",
            "ww_0zzzy_animations",
            "ww_0zzzy",
            "0zzzy_animation",
            "0zzzy_animations",
            "0zzzy animations",
            "11365-sims4-0zzzy-animations",
            "ww animation - 0zzzy",
        ],
        "ww_creator_aliases": ["0zzzy"],
        "name": "WW Animation - 0zzzy",
        "creator": "0zzzy",
        "mod_title": "WW Animation - 0zzzy",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.0.6",
        "links": [
            (
                "LoversLab (공식)",
                "[SIMS4] 0zzzy Animations | 0zzzy",
                "https://www.loverslab.com/files/file/11365-sims4-0zzzy-animations/",
            )
        ],
    },
    {
        "keywords": [
            "adakasay_ww_animations_tot.package",
            "adakasay_ww_animations_ll_.package",
            "adakasay_ww_animations_ll_p2.package",
            "adakasay_ww_animations_strapon.package",
            "adakasay_ww_animations_tot",
            "adakasay_ww_animations_ll_",
            "adakasay_ww_animations_ll_p2",
            "adakasay_ww_animations_strapon",
            "adakasay_ww_animations",
            "adakasay_ww",
            "adakasay",
            "34506-adakasays-wickedwhims-animations",
            "ww animation - adakasay",
        ],
        "ww_creator_aliases": ["adakasay"],
        "name": "WW Animation - Adakasay",
        "creator": "Adakasay",
        "mod_title": "WW Animation - Adakasay",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.11.04",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 4개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (4개 파일 모두 다운로드)",
                "description": "ADAkASAY_WW_animations_TOT, ADAkASAY_WW_animations_LL_, ADAkASAY_WW_animations_LL_p2, ADAkASAY_WW_animations_STRAPON 4개를 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "아래 4개 애니메이션 파일 중 원하는 항목을 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {
                "file_name": "ADAkASAY_WW_animations_TOT.package",
                "label": "ADAkASAY_WW_animations_TOT",
            },
            {
                "file_name": "ADAkASAY_WW_animations_LL_.package",
                "label": "ADAkASAY_WW_animations_LL_",
            },
            {
                "file_name": "ADAkASAY_WW_animations_LL_p2.package",
                "label": "ADAkASAY_WW_animations_LL_p2",
            },
            {
                "file_name": "ADAkASAY_WW_animations_STRAPON.package",
                "label": "ADAkASAY_WW_animations_STRAPON",
            },
        ],
        "links": [
            (
                "LoversLab (공식)",
                "ADAKASAY's WickedWhims Animations - Update November 4th | Adakasay",
                "https://www.loverslab.com/files/file/34506-adakasays-wickedwhims-animations-%E2%80%8B%E2%80%8B-update-november-4th/",
            )
        ],
    },
    {
        "keywords": [
            "ww_aftermathdna_animations.package",
            "ww_aftermathdna_animations.zip",
            "ww_aftermathdna_animations",
            "ww_aftermathdna_animation",
            "ww_aftermathdna",
            "aftermathdna_animations",
            "aftermathdna_animation",
            "aftermathdna animations",
            "aftermathdna",
            "35783-the-sims-4-aftermathdnas-animations-for-wicked-whims",
            "ww animation - aftermathdna",
        ],
        "ww_creator_aliases": ["aftermathdna"],
        "name": "WW Animation - AftermathDNA",
        "creator": "AftermathDNA",
        "mod_title": "WW Animation - AftermathDNA",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.0.13",
        "links": [
            (
                "LoversLab (공식)",
                "The Sims 4: AftermathDNA's Animations for Wicked Whims | AftermathDNA",
                "https://www.loverslab.com/files/file/35783-the-sims-4-aftermathdnas-animations-for-wicked-whims/",
            )
        ],
    },
    {
        "keywords": [
            "ww_alchemistanimations.package",
            "ww_alchemistanimations_femdom.package",
            "ww_alchemistanimations_cuckold.package",
            "ww_alchemistanimations_femdom",
            "ww_alchemistanimations_cuckold",
            "ww_alchemistanimations",
            "ww_alchemist",
            "alchemistanimations",
            "alchemist_animations",
            "alchemist animations",
            "alchemists-animations",
            "ww animation - alchemist",
        ],
        "ww_creator_aliases": ["alchemist"],
        "name": "WW Animation - Alchemist",
        "creator": "Alchemist",
        "mod_title": "WW Animation - Alchemist",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.11.25",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 3개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (3개 파일 모두 다운로드)",
                "description": "WW_AlchemistAnimations, WW_AlchemistAnimations_Femdom, WW_AlchemistAnimations_Cuckold 3개를 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "아래 3개 애니메이션 파일 중 원하는 항목을 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {
                "file_name": "WW_AlchemistAnimations.package",
                "label": "WW_AlchemistAnimations",
            },
            {
                "file_name": "WW_AlchemistAnimations_Femdom.package",
                "label": "WW_AlchemistAnimations_Femdom",
            },
            {
                "file_name": "WW_AlchemistAnimations_Cuckold.package",
                "label": "WW_AlchemistAnimations_Cuckold",
            },
        ],
        "links": [
            (
                "LoversLab (공식)",
                "⛧ Alchemist's Animations ⛧ (With Sound Effects) | Alchemist",
                "https://www.loverslab.com/files/file/30558-%E2%9B%A7-alchemists-animations-%E2%9B%A7-with-sound-effects/",
            )
        ],
    },
    {
        "keywords": [
            "amateurhour47.package",
            "amateurhour47.zip",
            "ww_amateurhour47.package",
            "ww_amateurhour47",
            "amateurhour47_animations",
            "amateurhour47 animations",
            "amateurhour47s-thighjob-animations",
            "amateurhour47",
            "ww animation - amateurhour47",
        ],
        "ww_creator_aliases": ["amateurhour47"],
        "name": "WW Animation - AmateurHour47",
        "creator": "AmateurHour47",
        "mod_title": "WW Animation - AmateurHour47",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2024.04.20",
        "links": [
            (
                "LoversLab (공식)",
                "AmateurHour47's Thighjob Animations (Custom SFX ⧖) | AmateurHour47",
                "https://www.loverslab.com/files/file/31633-amateurhour47s-thighjob-animations-custom-sfx-%E2%A7%96/",
            )
        ],
    },
    {
        "keywords": [
            "climax_missionario.package",
            "oral_otesouro.package",
            "preliminar_amorzinho.package",
            "vaginal_abraco.package",
            "vaginal_borboleta.package",
            "vaginal_cavalgada.package",
            "vaginal_cavalgadasentado.package",
            "vaginal_deladinho.package",
            "vaginal_dequatro.package",
            "vaginal_dequatro2.package",
            "vaginal_farao.package",
            "vaginal_pousoforcado.package",
            "vaginal_t_invertido.package",
            "vaginal_t_invertido2.package",
            "climax_missionario",
            "oral_otesouro",
            "preliminar_amorzinho",
            "vaginal_abraco",
            "vaginal_borboleta",
            "vaginal_cavalgada",
            "vaginal_cavalgadasentado",
            "vaginal_deladinho",
            "vaginal_dequatro",
            "vaginal_dequatro2",
            "vaginal_farao",
            "vaginal_pousoforcado",
            "vaginal_t_invertido",
            "vaginal_t_invertido2",
            "amorzinho",
            "15118-teste-amorzinho",
            "teste-amorzinho",
            "ww_amorzinho",
            "ww animation - amorzinho",
        ],
        "ww_creator_aliases": ["amorzinho"],
        "name": "WW Animation - amorzinho",
        "creator": "amorzinho",
        "mod_title": "WW Animation - amorzinho",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.0.0",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 14개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (14개 파일 모두 다운로드)",
                "description": "amorzinho WW 애니메이션 패키지 14개 파일을 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "아래 14개 애니메이션 파일 중 원하는 항목을 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {"file_name": "climax_missionario.package", "label": "climax_missionario"},
            {"file_name": "oral_otesouro.package", "label": "oral_otesouro"},
            {"file_name": "preliminar_amorzinho.package", "label": "preliminar_amorzinho"},
            {"file_name": "vaginal_abraco.package", "label": "vaginal_abraco"},
            {"file_name": "vaginal_borboleta.package", "label": "vaginal_borboleta"},
            {"file_name": "vaginal_cavalgada.package", "label": "vaginal_cavalgada"},
            {"file_name": "Vaginal_CavalgadaSentado.package", "label": "Vaginal_CavalgadaSentado"},
            {"file_name": "Vaginal_DeLadinho.package", "label": "Vaginal_DeLadinho"},
            {"file_name": "Vaginal_DeQuatro.package", "label": "Vaginal_DeQuatro"},
            {"file_name": "Vaginal_DeQuatro2.package", "label": "Vaginal_DeQuatro2"},
            {"file_name": "Vaginal_Farao.package", "label": "Vaginal_Farao"},
            {"file_name": "Vaginal_PousoForcado.package", "label": "Vaginal_PousoForcado"},
            {"file_name": "Vaginal_T_Invertido.package", "label": "Vaginal_T_Invertido"},
            {"file_name": "Vaginal_T_Invertido2.package", "label": "Vaginal_T_Invertido2"},
        ],
        "links": [
            (
                "LoversLab (공식)",
                "Teste Amorzinho | amorzinho",
                "https://www.loverslab.com/files/file/15118-teste-amorzinho/",
            )
        ],
    },
    {
        "keywords": [
            "ww_amra72_animations.package",
            "ww_amra72_animations_ap.package",
            "ww_amra72_custom_sounds.package",
            "ww_amra72_animations_update_(12.04.2023).zip",
            "ww_amra72_animations_ap",
            "ww_amra72_custom_sounds",
            "ww_amra72_animations",
            "ww_amra72",
            "amra72_animations",
            "amra72 animations",
            "3140-wip-amra72s-sex-animation-for-wickedwhims",
            "amra72",
            "ww animation - amra72",
        ],
        "ww_creator_aliases": ["amra72"],
        "name": "WW Animation - Amra72",
        "creator": "Amra72",
        "mod_title": "WW Animation - Amra72",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2023.04.12",
        "preferred_archive_name": "WW_Amra72_Animations_Update_(12.04.2023).zip",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 ZIP 내 3개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (3개 파일 모두 다운로드)",
                "description": "WW_Amra72_Animations_Update_(12.04.2023).zip 내부 3개 파일(WW_Amra72_Animations, WW_Amra72_Animations_AP, WW_Amra72_Custom_Sounds)을 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "ZIP 압축 파일 내 3개 파일 중 원하는 항목만 여러 개 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {"file_name": "WW_Amra72_Animations.package", "label": "WW_Amra72_Animations"},
            {"file_name": "WW_Amra72_Animations_AP.package", "label": "WW_Amra72_Animations_AP"},
            {"file_name": "WW_Amra72_Custom_Sounds.package", "label": "WW_Amra72_Custom_Sounds"},
        ],
        "links": [
            (
                "LoversLab (공식)",
                "[WIP] Amra72's Sex Animation for WickedWhims | Amra72",
                "https://www.loverslab.com/files/file/3140-wip-amra72s-sex-animation-for-wickedwhims/",
            )
        ],
    },
    {
        "keywords": [
            "anarcis_ww",
            "anarcis ww",
            "anarcis_anim",
            "anarcis anim",
            "anarcis_animations",
            "anarcis animations",
            "ww_anarcis",
            "ww anarcis",
            "anarcis-animations-for-wickedwhims",
            "ww animation - anarcis",
        ],
        "ww_creator_aliases": ["anarcis"],
        "name": "WW Animation - Anarcis",
        "creator": "Anarcis",
        "mod_title": "WW Animation - Anarcis",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.11.27",
        "links": [
            (
                "Wicked.cc (공식)",
                "Anarcis Animations for WickedWhims - WickedCC",
                "https://wicked.cc/animations/anarcis/anarcis-animations-for-wickedwhims/",
            )
        ],
    },
    {
        "keywords": [
            "ww_anonny_animations.package",
            "ww_anonny_animations.zip",
            "ww_anonny_animations",
            "ww_anonny_animation",
            "ww_anonny",
            "anonny_ww",
            "anonny ww",
            "anonny_anim",
            "anonny anim",
            "anonny_animations",
            "anonny animations",
            "3639-sims-4-anonnys-sex-animations-for-wickedwhims",
            "ww animation - anonny",
        ],
        "ww_creator_aliases": ["anonny"],
        "name": "WW Animation - Anonny",
        "creator": "Anonny",
        "mod_title": "WW Animation - Anonny",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.7",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4] Anonny's Sex Animations for WickedWhims | Anonny",
                "https://www.loverslab.com/files/file/3639-sims-4-anonnys-sex-animations-for-wickedwhims/",
            )
        ],
    },
    {
        "keywords": [
            "ww_artmiel_animations.package",
            "ww_artmiel_animations.zip",
            "ww_artmiel_animations",
            "ww_artmiel_animation",
            "ww_artmiel",
            "artmiel_ww",
            "artmiel ww",
            "artmiel_anim",
            "artmiel anim",
            "artmiel_animations",
            "artmiel animations",
            "13468-artmiel-animations",
            "artmiel",
            "ww animation - artmiel",
        ],
        "ww_creator_aliases": ["artmiel"],
        "name": "WW Animation - Artmiel",
        "creator": "Artmiel",
        "mod_title": "WW Animation - Artmiel",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2021.06.29",
        "links": [
            (
                "LoversLab (공식)",
                "Artmiel Animations | Artmiel",
                "https://www.loverslab.com/files/file/13468-artmiel-animations/",
            )
        ],
    },
    {
        "keywords": [
            "ww_asketo_animations.package",
            "ww_asketo_animations.zip",
            "ww_asketo_animations",
            "ww_asketo",
            "asketo_ww",
            "asketo ww",
            "asketo_anim",
            "asketo anim",
            "asketo_animations",
            "asketo animations",
            "9127-asketos-animations-for-whickedwhims-and-some-objects-for-ts4",
            "asketo",
            "ww animation - asketo",
        ],
        "ww_creator_aliases": ["asketo"],
        "name": "WW Animation - asketo",
        "creator": "asketo",
        "mod_title": "WW Animation - asketo",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2020.09.18",
        "links": [
            (
                "LoversLab (공식)",
                "asketo's animations for WhickedWhims and some objects for TS4 | asketo",
                "https://www.loverslab.com/files/file/9127-asketos-animations-for-whickedwhims-and-some-objects-for-ts4/",
            )
        ],
    },
    {
        "keywords": [
            "ww_aske_animations.package",
            "ww_aske_animations.zip",
            "ww_aske_animations",
            "ww_aske",
            "aske_ww",
            "aske ww",
            "aske_anim",
            "aske anim",
            "aske_animations",
            "aske animations",
            "8766-aske-sex-animations-070319",
            "aske-sex-animations",
            "ww animation - aske",
        ],
        "ww_creator_aliases": ["aske"],
        "name": "WW Animation - ASKE",
        "creator": "ASKE",
        "mod_title": "WW Animation - ASKE",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.4",
        "links": [
            (
                "LoversLab (공식)",
                "ASKE Sex Animations (07.03.19) | ASKE",
                "https://www.loverslab.com/files/file/8766-aske-sex-animations-070319/",
            )
        ],
    },
    {
        "keywords": [
            "ww_atrois_animations.package",
            "ww_atrois_animations.zip",
            "ww_atrois_animations",
            "ww_atrois",
            "atrois_ww",
            "atrois ww",
            "atrois_anim",
            "atrois anim",
            "atrois_animations",
            "atrois animations",
            "a-trois",
            "4697-sims-4-a-trois-sex-animations-for-ww-0806-ll-and-patreon",
            "atrois",
            "ww animation - atrois",
        ],
        "ww_creator_aliases": ["atrois", "a-trois", "a trois"],
        "name": "WW Animation - ATrois",
        "creator": "ATrois",
        "mod_title": "WW Animation - ATrois",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.08.06",
        "preferred_archive_name": "1010.rar",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4] A-Trois Sex Animations for WW 08.06 (LL and Patreon) | ATrois",
                "https://www.loverslab.com/files/file/4697-sims-4-a-trois-sex-animations-for-ww-0806-ll-and-patreon/",
            )
        ],
    },
    {
        "keywords": [
            "ww_awsomeanimation_animations.package",
            "ww_awsome_animations.package",
            "ww_awsome_animations.zip",
            "ww_awsome_animations",
            "ww_awsome",
            "awsomeanimation",
            "awsome_ww",
            "awsome ww",
            "awsome_anim",
            "awsome anim",
            "awsome_animations",
            "awsome animations",
            "awsome1",
            "ww animation - awsome",
        ],
        "ww_creator_aliases": ["awsome", "awsome1"],
        "name": "WW Animation - AWSOME",
        "creator": "AWSOME",
        "mod_title": "WW Animation - AWSOME",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.11.22",
        "links": [
            (
                "Patreon (공식)",
                "AWSOME Animation | Patreon",
                "https://www.patreon.com/awsome1/posts/awsomeanimation-161337996",
            )
        ],
    },
    {
        "keywords": [
            "ww_ayone_animations.package",
            "ww_ayone_animations.zip",
            "ww_ayone_animations",
            "ww_ayone",
            "ayone_ww",
            "ayone ww",
            "ayone_anim",
            "ayone anim",
            "ayone_animations",
            "ayone animations",
            "ayone",
            "ww animation - ayone",
        ],
        "ww_creator_aliases": ["ayone"],
        "name": "WW Animation - AYONE",
        "creator": "AYONE",
        "mod_title": "WW Animation - AYONE",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2025.01.11",
        "links": [
            (
                "Kemono (공식)",
                "AYONE WW Animations | Kemono",
                "https://kemono.cr/patreon/user/64723804/post/114430931",
            )
        ],
    },
    {
        "keywords": [
            "azmodan22_ww",
            "azmodan22 ww",
            "azmodan22_anim",
            "azmodan22 anim",
            "azmodan22_animations",
            "azmodan22 animations",
            "ww_azmodan22",
            "ww azmodan22",
            "azmodan22-wickedwhims-sex-animations",
            "ww animation - azmodan22",
        ],
        "ww_creator_aliases": ["azmodan22"],
        "name": "WW Animation - Azmodan22",
        "creator": "Azmodan22",
        "mod_title": "WW Animation - Azmodan22",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2024.12.20",
        "links": [
            (
                "Wicked.cc (공식)",
                "Azmodan22 WickedWhims Sex Animations - WickedCC",
                "https://wicked.cc/animations/azmodan22/azmodan22-wickedwhims-sex-animations",
            ),
        ],
    },
    {
        "keywords": [
            "ww_baiqing_animations.package",
            "ww_baiqing_animations.zip",
            "ww_baiqing_animations",
            "ww_baiqing",
            "baiqing_ww",
            "baiqing ww",
            "baiqing_anim",
            "baiqing anim",
            "baiqing_animations",
            "baiqing animations",
            "26512-sims-4wip-baiqing-animations-for-ww-20052026-v",
            "baiqing",
            "ww animation - baiqing",
        ],
        "ww_creator_aliases": ["baiqing"],
        "name": "WW Animation - BaiQing",
        "creator": "BaiQing",
        "mod_title": "WW Animation - BaiQing",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.05.20",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4][WIP] BaiQing Animations for WW (20.05.2026) | BaiQing",
                "https://www.loverslab.com/files/file/26512-sims-4wip-baiqing-animations-for-ww-20052026-v/",
            )
        ],
    },
    {
        "keywords": [
            "ww_batyastudio_animations.package",
            "ww_batyastudio_animations.zip",
            "ww_batyastudio_animations",
            "ww_batyastudio",
            "batyastudio_ww",
            "batyastudio ww",
            "batyastudio_anim",
            "batyastudio anim",
            "batyastudio_animations",
            "batyastudio animations",
            "4339-sims-4-batyastudio-animations-for-wicked-whims-07082017",
            "batyastudio",
            "ww animation - batyastudio",
        ],
        "ww_creator_aliases": ["batyastudio"],
        "name": "WW Animation - BatyaStudio",
        "creator": "BatyaStudio",
        "mod_title": "WW Animation - BatyaStudio",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2017.08.07",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4] BatyaStudio Animations for Wicked Whims (07.08.2017) | BatyaStudio",
                "https://www.loverslab.com/files/file/4339-sims-4-batyastudio-animations-for-wicked-whims-07082017/",
            )
        ],
    },
    {
        "keywords": [
            "ww_beebavel_animations.package",
            "ww_beebavel_animations.zip",
            "ww_beebavel_animations",
            "ww_beebavel",
            "beebavel_ww",
            "beebavel ww",
            "beebavel_anim",
            "beebavel anim",
            "beebavel_animations",
            "beebavel animations",
            "beebavel-animations-vanilla-harem-yaoi-bdsm",
            "beebavel",
            "ww animation - beebavel",
        ],
        "ww_creator_aliases": ["beebavel"],
        "name": "WW Animation - Beebavel",
        "creator": "Beebavel",
        "mod_title": "WW Animation - Beebavel",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.01.22",
        "links": [
            (
                "Wicked.cc (공식)",
                "Beebavel Animations (Vanilla / Harem / Yaoi / BDSM) - WickedCC",
                "https://wicked.cc/animations/beebavel/beebavel-animations-vanilla-harem-yaoi-bdsm",
            )
        ],
    },
    {
        "keywords": [
            "ww_beyondjuicy_animations.package",
            "ww_beyondjuicy_animations.zip",
            "ww_beyondjuicy_animations",
            "ww_beyondjuicy",
            "beyondjuicy_ww",
            "beyondjuicy ww",
            "beyondjuicy_anim",
            "beyondjuicy anim",
            "beyondjuicy_animations",
            "beyondjuicy animations",
            "beyond juicy animations",
            "beyond juicy",
            "beyondjuicy",
            "simdisticexe",
            "19732-simdisticexe",
            "ww animation - beyond juicy",
        ],
        "ww_creator_aliases": ["beyond juicy", "beyondjuicy", "simdisticexe"],
        "name": "WW Animation - Beyond Juicy",
        "creator": "Beyond Juicy",
        "mod_title": "WW Animation - Beyond Juicy",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.0.2",
        "links": [
            (
                "LoversLab (공식)",
                "Simdistic.exe - Beyond Juicy Animations | Beyond Juicy",
                "https://www.loverslab.com/files/file/19732-simdisticexe-%E2%9C%A8-beyond-juicy-animations%E2%9C%A8/",
            )
        ],
    },
    {
        "keywords": [
            "ww_bigbadbunny_animations.package",
            "ww_bigbadbunny_animations.zip",
            "ww_bigbadbunny_animations",
            "ww_bigbadbunny",
            "bigbadbunny_ww",
            "bigbadbunny ww",
            "bigbadbunny_anim",
            "bigbadbunny anim",
            "bigbadbunny_animations",
            "bigbadbunny animations",
            "23426-sims-4-bigbadbunnys-animations-for-wickedwhims-update-november-16-2026",
            "bigbadbunny",
            "ww animation - bigbadbunny",
        ],
        "ww_creator_aliases": ["bigbadbunny"],
        "name": "WW Animation - BigBadBunny",
        "creator": "BigBadBunny",
        "mod_title": "WW Animation - BigBadBunny",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.5.8",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4] BigBadBunny's Animations for WickedWhims (Update November 16, 2026) | BigBadBunny",
                "https://www.loverslab.com/files/file/23426-sims-4-bigbadbunnys-animations-for-wickedwhims-update-november-16-2026/",
            )
        ],
    },
    {
        "keywords": [
            "ww_biggieanimations_animations.package",
            "ww_biggie_animations.package",
            "ww_biggieanimations_animations.zip",
            "ww_biggie_animations.zip",
            "ww_biggieanimations",
            "ww_biggie_animations",
            "ww_biggie",
            "biggieanimations_ww",
            "biggieanimations ww",
            "biggie_ww",
            "biggie ww",
            "biggie_anim",
            "biggie anim",
            "biggie_animations",
            "biggie animations",
            "27641-sims-4-biggie-wickedwhims-exclusive-big-dick-animations",
            "biggieanimations",
            "ww animation - biggieanimations",
        ],
        "ww_creator_aliases": ["biggieanimations", "biggie"],
        "name": "WW Animation - BiggieAnimations",
        "creator": "BiggieAnimations",
        "mod_title": "WW Animation - BiggieAnimations",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "0.9",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4] Biggie WickedWhims Exclusive Animations | BiggieAnimations",
                "https://www.loverslab.com/files/file/27641-sims-4-biggie-wickedwhims-exclusive-big-dick-animations/",
            )
        ],
    },
    {
        "keywords": [
            "ww_bioaddict_animations.package",
            "ww_bioaddict_animations.zip",
            "ww_bioaddict_animations",
            "ww_bioaddict",
            "bioaddict_ww",
            "bioaddict ww",
            "bioaddict_anim",
            "bioaddict anim",
            "bioaddict_animations",
            "bioaddict animations",
            "4212-bioaddicts-animations-for-wickedwhims",
            "bioaddict",
            "ww animation - bioaddict",
        ],
        "ww_creator_aliases": ["bioaddict"],
        "name": "WW Animation - bioaddict",
        "creator": "bioaddict",
        "mod_title": "WW Animation - bioaddict",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "3.0",
        "links": [
            (
                "LoversLab (공식)",
                "bioaddict's Animations for WickedWhims | bioaddict",
                "https://www.loverslab.com/files/file/4212-bioaddicts-animations-for-wickedwhims/",
            )
        ],
    },
    {
        "keywords": [
            "ww_bobahloo_animations.package",
            "ww_bobahloo_animations.zip",
            "ww_bobahloo_animations",
            "ww_bobahloo",
            "bobahloo_ww",
            "bobahloo ww",
            "bobahloo_anim",
            "bobahloo anim",
            "bobahloo_animations",
            "bobahloo animations",
            "12576-bobahloo-bondagebdsm-roleplay-animations-for-wicked-whims-ts4",
            "bobahloo",
            "ww animation - bobahloo",
        ],
        "ww_creator_aliases": ["bobahloo"],
        "name": "WW Animation - bobahloo",
        "creator": "bobahloo",
        "mod_title": "WW Animation - bobahloo",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.4.6",
        "links": [
            (
                "LoversLab (공식)",
                "bobahloo Bondage/BDSM Roleplay Animations for Wicked Whims (TS4) | bobahloo",
                "https://www.loverslab.com/files/file/12576-bobahloo-bondagebdsm-roleplay-animations-for-wicked-whims-ts4/",
            )
        ],
    },
    {
        "keywords": [
            "ww_candy_animations.package",
            "ww_candy_animations.zip",
            "ww_candy_animations",
            "ww_candy",
            "candy_ww",
            "candy ww",
            "candy_anim",
            "candy anim",
            "candy_animations",
            "candy animations",
            "candyanimations",
            "38254-candy-animations-v02-4-new-animation-dec-22-24",
            "ww animation - candy",
        ],
        "ww_creator_aliases": ["candy"],
        "name": "WW Animation - Candy",
        "creator": "Candy",
        "mod_title": "WW Animation - Candy",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2024.12.22",
        "preferred_archive_name": "WW_Candy_Animations.package",
        "links": [
            (
                "LoversLab (공식)",
                "Candy Animations v0.2 (4 new animation) (Dec 22, 24) | Candy",
                "https://www.loverslab.com/files/file/38254-candy-animations-v02-4-new-animation-dec-22-24/",
            )
        ],
    },
    {
        "keywords": [
            "ww_chimochicchi_animations.package",
            "ww_chimochicchi_animations.zip",
            "ww_chimochicchi_animations",
            "ww_chimochicchi",
            "chimochicchi_ww",
            "chimochicchi ww",
            "chimochicchi_anim",
            "chimochicchi anim",
            "chimochicchi_animations",
            "chimochicchi animations",
            "7603-sims4-chimochicchi-animations-for-wickedwhims-update-20200302",
            "chimochicchi",
            "ww animation - chimochicchi",
        ],
        "ww_creator_aliases": ["chimochicchi"],
        "name": "WW Animation - Chimochicchi",
        "creator": "Chimochicchi",
        "mod_title": "WW Animation - Chimochicchi",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2020.03.02",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims4] Chimochicchi Animations for WickedWhims (Update 2020/03/02) | Chimochicchi",
                "https://www.loverslab.com/files/file/7603-sims4-chimochicchi-animations-for-wickedwhims-update-20200302/",
            )
        ],
    },
    {
        "keywords": [
            "defaultdanceww.package",
            "defaultdanceww",
            "ww_chrispyre_animations",
            "ww_chrispyre",
            "ww_chris_pyre",
            "chrispyre_ww",
            "chrispyre ww",
            "chris_pyre_ww",
            "chrispyre_anim",
            "chrispyre anim",
            "chrispyre_animations",
            "chrispyre animations",
            "chris pyre animations",
            "25368-default-dancing-for-male-strippers",
            "default dancing for male strippers",
            "default_dancing_for_male_strippers",
            "chrispyre",
            "chris_pyre",
            "chris pyre",
            "ww animation - chris pyre",
        ],
        "ww_creator_aliases": ["chris pyre", "chrispyre", "chris_pyre"],
        "name": "WW Animation - Chris Pyre",
        "creator": "Chris Pyre",
        "mod_title": "WW Animation - Chris Pyre",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.0.0",
        "preferred_archive_name": "DefaultDanceWW.package",
        "links": [
            (
                "LoversLab (공식)",
                "Default Dancing for Male Strippers | Chris Pyre",
                "https://www.loverslab.com/files/file/25368-default-dancing-for-male-strippers/",
            )
        ],
    },
    {
        "keywords": [
            "ww_cinse_animations.package",
            "ww_cinse_animations.zip",
            "ww_cinse_animations",
            "ww_cinse",
            "cinse_ww",
            "cinse ww",
            "cinse_anim",
            "cinse anim",
            "cinse_animations",
            "cinse animations",
            "38316-sims-4-cinse-animations-for-wicked-whims-updated-010425",
            "cinse",
            "ww animation - cinse",
        ],
        "ww_creator_aliases": ["cinse"],
        "name": "WW Animation - Cinse",
        "creator": "Cinse",
        "mod_title": "WW Animation - Cinse",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "1.0.1",
        "links": [
            (
                "LoversLab (공식)",
                "[Sims 4] Cinse Animations for Wicked Whims (Updated 01/04/25) | Cinse",
                "https://www.loverslab.com/files/file/38316-sims-4-cinse-animations-for-wicked-whims-updated-010425/",
            )
        ],
    },
    {
        "keywords": [
            "ww_cipher uvs_animations.package",
            "ww_cipher uvs_animations",
            "ww_cipher_animations",
            "ww_cipher",
            "cipher_ww",
            "cipher ww",
            "cipher_anim",
            "cipher anim",
            "cipher_animations",
            "cipher animations",
            "cipher_uvs",
            "cipher uvs",
            "cipher-uvs-wicked-animations",
            "ww animation - cipher",
        ],
        "ww_creator_aliases": ["cipher"],
        "name": "WW Animation - CIPHER",
        "creator": "CIPHER",
        "mod_title": "WW Animation - CIPHER",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2024.10.11",
        "preferred_archive_name": "WW_CIPHER UVS_Animations.package",
        "links": [
            (
                "Wicked.cc (공식)",
                "CIPHER UVS Wicked Animations - WickedCC",
                "https://wicked.cc/animations/cipher/cipher-uvs-wicked-animations/",
            )
        ],
    },
    {
        "keywords": [
            "ww_creamydelicious_simlish_animations.package",
            "ww_creamydelicious_animations.package",
            "ww_creamydelicious_simlish_animations",
            "ww_creamydelicious_animations",
            "ww_creamydelicious",
            "creamydelicious_ww",
            "creamydelicious ww",
            "creamydelicious_anim",
            "creamydelicious anim",
            "creamydelicious_animations",
            "creamydelicious animations",
            "creamydelicious-animations",
            "creamydelicious",
            "ww animation - creamydelicious",
        ],
        "ww_creator_aliases": ["creamydelicious"],
        "name": "WW Animation - Creamydelicious",
        "creator": "Creamydelicious",
        "mod_title": "WW Animation - Creamydelicious",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.10.11",
        "requires_option_modal": True,
        "option_modal_mode": "multi_file_select",
        "option_modal_prompt": "다운로드 방식을 선택해 주세요. ('전체 다운로드' 시 2개 모두 설치 / '선택 다운로드' 시 원하는 파일만 다중 선택)",
        "option_presets": [
            {
                "file_name": "download_mode:all",
                "mode": "all",
                "label": "전체 다운로드 (2개 파일 모두 다운로드)",
                "description": "WW_Creamydelicious_Simlish_Animations, WW_Creamydelicious_Animations 2개를 모두 다운로드합니다.",
            },
            {
                "file_name": "download_mode:select",
                "mode": "select",
                "label": "선택 다운로드 (원하는 파일 다중 선택)",
                "description": "아래 2개 애니메이션 파일 중 원하는 항목을 선택해 다운로드합니다.",
            },
        ],
        "optional_addons": [
            {
                "file_name": "WW_Creamydelicious_Simlish_Animations.package",
                "label": "WW_Creamydelicious_Simlish_Animations",
            },
            {
                "file_name": "WW_Creamydelicious_Animations.package",
                "label": "WW_Creamydelicious_Animations",
            },
        ],
        "links": [
            (
                "Wicked.cc (공식)",
                "Creamydelicious Animations - WickedCC",
                "https://wicked.cc/animations/creamydelicious/creamydelicious-animations/",
            )
        ],
    },
    {
        "keywords": [
            "ww_cyber_samurai_animations.package",
            "ww_cybersamurai_animations.package",
            "ww_cyber_samurai_animations.zip",
            "ww_cyber_samurai_animations",
            "ww_cybersamurai_animations",
            "ww_cyber_samurai",
            "ww_cybersamurai",
            "cyber_samurai_ww",
            "cyber_samurai ww",
            "cybersamurai_ww",
            "cyber_samurai_anim",
            "cyber_samurai anim",
            "cyber_samurai_animations",
            "cyber_samurai animations",
            "20284-ww-cyber_samurai-animations-for-wickedwhims",
            "cyber_samurai",
            "cybersamurai",
            "cyber samurai",
            "ww animation - cyber_samurai",
        ],
        "ww_creator_aliases": ["cyber_samurai", "cybersamurai", "cyber samurai"],
        "name": "WW Animation - Cyber_Samurai",
        "creator": "Cyber_Samurai",
        "mod_title": "WW Animation - Cyber_Samurai",
        "override_mod_title": True,
        "is_ww_animation": True,
        "version": "2026.07.09",
        "links": [
            (
                "LoversLab (공식)",
                "WW Cyber_Samurai Animations for WickedWhims | Cyber_Samurai",
                "https://www.loverslab.com/files/file/20284-%E2%99%A5-ww-cyber_samurai-animations-for-wickedwhims-%E2%99%A5/",
            )
        ],
    },
]

# 신뢰할 수 있는 심즈 4 배포 도메인 목록
RELIABLE_DOMAINS = [
    ("curseforge.com", "CurseForge"),
    ("patreon.com", "Patreon"),
    ("itch.io", "Itch.io"),
    ("modthesims.info", "ModTheSims"),
    ("simfileshare.net", "SimFileShare"),
    ("tumblr.com", "Tumblr"),
    ("postype.com", "포스타입 (Postype)"),
    ("blog.naver.com", "네이버 블로그 참고 (무료)"),
    ("dcinside.com", "디시인사이드"),
    ("drive.google.com", "Google Drive"),
    ("scumbumbomods.com", "Scumbumbo Mods"),
    ("wicked.cc", "Wicked.cc"),
    ("wickedwhimsmod.com", "WickedWhims Official"),
    ("loverslab.com", "LoversLab"),
    ("kemono.cr", "Kemono"),
    ("deaderpool-mccc.com", "Deaderpool MCCC"),
    ("sims4ai.virtualconscious.com", "Sims 4 AI Official"),
    ("s4m-byok.prmptplus.chatgpt.site", "S4m AI Chat BYOK Official"),
    ("github.com", "GitHub"),
    ("sims4studio.com", "Sims 4 Studio"),
    ("seebee.de", "ichschaf Sims 4 Mods"),
    ("kemzimamods.com", "KemZima Mods"),
    ("pandasama.com", "Pandasama Official"),
    ("lot51.cc", "Lot 51"),
    ("twistedmexi.com", "TwistedMexi"),
]

# 제외할 최상위/일반 루트 URL
IGNORED_ROOT_URLS = {
    "https://www.patreon.com",
    "https://patreon.com",
    "https://www.curseforge.com",
    "https://curseforge.com",
    "https://www.curseforge.com/sims4",
    "https://www.curseforge.com/sims4/mods",
    "https://postype.com",
    "https://www.postype.com",
    "https://github.com",
    "https://www.github.com",
    "https://www.tumblr.com",
    "https://tumblr.com",
    "https://modthesims.info",
    "https://www.modthesims.info",
    "https://db.modthesims.info",
    "https://itch.io",
    "https://www.loverslab.com",
    "https://loverslab.com",
    "https://www.dcinside.com",
    "https://dcinside.com",
    "https://gall.dcinside.com",
    "https://search.dcinside.com",
}

# 파일 바이너리 내부에서 무시할 비배포처 URL 프리픽스 (XML 스키마, API 엔드포인트, 에러 리포트 등)
IGNORED_INTERNAL_URL_PREFIXES = (
    "http://www.w3.org",
    "https://www.w3.org",
    "http://purl.org",
    "https://purl.org",
    "http://adobe.com",
    "https://adobe.com",
    "http://ns.adobe.com",
    "https://ns.adobe.com",
    "https://integrate.api.nvidia.com",
    "https://generativelanguage.googleapis.com",
    "https://api.openai.com",
    "https://api.cloudflare.com",
    "https://router.huggingface.co",
    "http://127.0.0.1",
    "http://localhost",
    "https://simsafterdark.com",
    "https://discord.gg",
    "https://discord.com",
    "https://support.patreon.com",
    "https://wicked.cc/contact",
    "https://frankkmods.com",
    "https://www.lovense.com",
    "http://wonderf.cluster026.hosting.ovh.net",
    "http://twistedmexi.com/betterexceptions/knownexceptions.php",
    "https://twistedmexi.com/betterexceptions/knownexceptions.php",
)

# 무시할 일반 파이썬/심즈 기본 모듈명 및 튜닝 속성명
GENERIC_INTERNAL_NAMES = {
    "__init__", "injector", "config", "enums", "commands", "reload", "utils",
    "version", "patches", "snippets", "main", "core", "common", "settings",
    "tuning", "helpers", "elements", "ctypes", "services", "sims4", "llamalogic",
    "modfilemanifest", "xml_injector", "_do_not_unzip_", "test", "tests",
}


def extract_date_from_filename(text: str) -> str:
    """파일명, 폴더명 또는 제목에 버전 숫자 대신 '날짜'만 표기된 경우 이를 감지하여
    비교가 가능한 표준 날짜 형식('YYYY.MM.DD')으로 변환해 반환합니다.
    (직접 수정 및 커스텀이 쉽도록 패턴별로 분리되어 있습니다.)
    지원 패턴:
      1) YYYY.MM.DD / YYYY-MM-DD / YYYY_MM_DD (예: 2026.03.15, 2026-03-15)
      2) DD.MM.YYYY / DD-MM-YYYY / MM.DD.YYYY (예: 15.03.2026, 03-15-2026)
      3) YY.MM.DD / DD.MM.YY / MM.DD.YY (예: 26.03.15, 27.09.25, [26.02.14])
      4) YYYYMMDD 8자리 또는 구분자/대괄호 안의 YYMMDD 6자리 (예: 20260315, [260315], _260315)
    """
    if not text:
        return ""

    # 1) YYYY.MM.DD / YYYY-MM-DD / YYYY_MM_DD (월/일이 2자리 0패딩된 날짜, MCCC의 2026.1.1과 구분)
    m_ymd4 = re.search(
        r"(?:^|[\s_\-\[\(])(201[4-9]|202[0-9])[\.\-_](0[1-9]|1[0-2])[\.\-_](0[1-9]|[12][0-9]|3[01])(?=$|[^0-9])",
        text,
    )
    if m_ymd4:
        return f"{m_ymd4.group(1)}.{m_ymd4.group(2)}.{m_ymd4.group(3)}"

    # 1-b) 하이픈(-) 구분 YYYY-M-D (예: AWSOMEanimation try ag.......2026-12-1 -> 2026.12.01, MCCC 2026.1.1과 구분)
    m_ymd_hyphen = re.search(
        r"(?:^|[\s_\-\.\[\(])(201[4-9]|202[0-9])-(0?[1-9]|1[0-2])-(0?[1-9]|[12][0-9]|3[01])(?=$|[^0-9])",
        text,
    )
    if m_ymd_hyphen:
        return f"{m_ymd_hyphen.group(1)}.{int(m_ymd_hyphen.group(2)):02d}.{int(m_ymd_hyphen.group(3)):02d}"

    # 2) DD.MM.YYYY 또는 MM.DD.YYYY
    m_dmy4 = re.search(
        r"(?:^|[\s_\-\[\(])([0-3][0-9])[\.\-_]([0-3][0-9])[\.\-_](201[4-9]|202[0-9])(?=$|[^0-9])",
        text,
    )
    if m_dmy4:
        n1, n2, yyyy = int(m_dmy4.group(1)), int(m_dmy4.group(2)), m_dmy4.group(3)
        if 1 <= n2 <= 12 and 1 <= n1 <= 31:
            return f"{yyyy}.{n2:02d}.{n1:02d}"
        if 1 <= n1 <= 12 and 1 <= n2 <= 31:
            return f"{yyyy}.{n1:02d}.{n2:02d}"

    # 3) 2자리 연도 날짜: YY.MM.DD / DD.MM.YY / MM.DD.YY (예: 26.03.15, 27.09.25)
    for m_2y in re.finditer(
        r"(?:^|[\s_\-\[\(])([0-3][0-9])[\.\-_]([0-3][0-9])[\.\-_]([0-3][0-9])(?=$|[^0-9.])",
        text,
    ):
        a, b, c = int(m_2y.group(1)), int(m_2y.group(2)), int(m_2y.group(3))
        # (a) B가 월(1~12)인 경우: YY.MM.DD 또는 DD.MM.YY 판별
        if 1 <= b <= 12:
            # A가 연도 범위를 벗어나거나(>26 또는 <14) C가 확실한 연도(14~26)인 경우 -> DD.MM.YY (유럽식, 예: 27.09.25)
            if (a > 26 or a < 14) and 14 <= c <= 26 and 1 <= a <= 31:
                return f"20{c:02d}.{b:02d}.{a:02d}"
            # A가 확실한 연도(14~26)이고 C가 일(1~31)인 경우 -> YY.MM.DD (한국식, 예: 26.03.15)
            if 14 <= a <= 26 and 1 <= c <= 31:
                return f"20{a:02d}.{b:02d}.{c:02d}"
        # (b) A가 월(1~12), B가 일(13~31), C가 연도(14~26)인 경우 -> MM.DD.YY (북미식, 예: 09.27.25)
        if 1 <= a <= 12 and 13 <= b <= 31 and 14 <= c <= 26:
            return f"20{c:02d}.{a:02d}.{b:02d}"

    # 4) 구분자 없는 8자리 YYYYMMDD (예: 20260315, [20260315]) 및
    #    공백/구분자 뒤 6자리 YYMMDD + 선택적 사이트·티어 구분자(L/P/G/K)
    #    복수의 날짜가 함께 적힌 경우(예: Azmodan 241122p 250205G) 가장 최신 날짜를 반환합니다.
    compact_dates: List[str] = []
    for m_8d in re.finditer(
        r"(?:^|[\s\[\(_\-'\"\\/])(201[4-9]|202[0-9])(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])(?:[LPGK])?(?=$|[\s\]\)_\-\\/.])",
        text,
        flags=re.IGNORECASE,
    ):
        yyyy, mm, dd = int(m_8d.group(1)), int(m_8d.group(2)), int(m_8d.group(3))
        try:
            datetime.date(yyyy, mm, dd)
            compact_dates.append(f"{yyyy:04d}.{mm:02d}.{dd:02d}")
        except ValueError:
            pass

    for m_6d in re.finditer(
        r"(?:^|[\s\[\(_\-'\"\\/])(1[4-9]|2[0-9])(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])(?:[LPGK])?(?=$|[\s\]\)_\-\\/.])",
        text,
        flags=re.IGNORECASE,
    ):
        yyyy = 2000 + int(m_6d.group(1))
        mm, dd = int(m_6d.group(2)), int(m_6d.group(3))
        try:
            datetime.date(yyyy, mm, dd)
            compact_dates.append(f"{yyyy:04d}.{mm:02d}.{dd:02d}")
        except ValueError:
            pass

    if compact_dates:
        return max(compact_dates)

    return ""


def extract_version_from_filename(filename: str) -> str:
    """파일명/폴더명에 버전(예: v1, v2, v4, v1.1, 0.1, 0.1.0, v2.986, V98G8 등) 또는
    날짜 버전(예: 2026.03.15, 26.03.15, 27.09.25, 20260315 등)이 명시되어 있으면
    버전 문자열을 반환하고, 적혀 있지 않으면 빈 문자열('')을 반환합니다.
    """
    if not filename:
        return ""
    is_wamtik = "wamtik" in filename.lower()
    stem = re.sub(r"\.(?:package|ts4script|zip|rar|7z)$", "", filename, flags=re.IGNORECASE)
    stem = re.sub(
        r"(?<=canvas_frame_override)_v[123]$|(?<=alllots)_v1$|(?<=retailthriftlots)_v2$|(?<=mirrorphoto)_v2(?=_genderneutral|$)",
        "",
        stem,
        flags=re.IGNORECASE,
    )
    # 0) 바람별 통합한글화모음 복합 버전 (V99G0a, V98Rb, V98R-alpha, V98-alpha, V98G8 등) 우선 추출
    # 단, 기존 V97.8R / V98a 형식은 아래 1) 규칙이 'v97.8R' / 'v98a'로 처리하도록 유지
    if is_wamtik:
        m_wamtik = re.search(
            r"(?:^|[\s_\-\[\(])V([0-9]+(?:\.[0-9]+)?)(?:(R)?(-alpha)|R([a-z])|([GBP])([0-9]+)([a-z]?))(?=$|[^a-zA-Z0-9.])",
            stem,
            flags=re.IGNORECASE,
        )
        if m_wamtik:
            num_part = m_wamtik.group(1)
            r_pre, alpha_suf = m_wamtik.group(2), m_wamtik.group(3)
            r_rev = m_wamtik.group(4)
            gbp, gnum, grev = m_wamtik.group(5), m_wamtik.group(6), m_wamtik.group(7)
            if alpha_suf:
                return f"V{num_part}{'R' if r_pre else ''}-alpha"
            if r_rev:
                return f"V{num_part}R{r_rev.lower()}"
            if gbp and gnum:
                return f"V{num_part}{gbp.upper()}{gnum}{(grev or '').lower()}"

    # 1) 명시적 v / ver / version 접두사가 있는 버전 (예: v4, v1.1, v2.986, v2a, V2.3, ChatPackv2_BabiesFamily)
    # 파이썬 정규식에서 언더바(_)는 단어 문자(\w)이므로 \b 대신 (?=$|[^a-zA-Z0-9.]) 경계를 사용합니다.
    m_v = re.search(
        r"(?:^|[\s_\-\.\[\(]|(?<=[a-zA-Z]))(?:v|ver|version)\.?\s*([0-9]+(?:\.[0-9]+)*[a-z]?)(?=$|[^a-zA-Z0-9.])",
        stem,
        flags=re.IGNORECASE,
    )
    if m_v:
        raw_v = m_v.group(1).lstrip("vV")
        if not is_wamtik and re.match(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)*[LP]$", raw_v):
            raw_v = raw_v[:-1]
        return f"v{raw_v}"
    # 1-b) 바람별 통합한글화모음 스타일 버전 (예: V98G8, V98B8, V98P8, V97.8R, V97.9R, V98R 등)
    m_vg = re.search(r"(?:^|[\s_\-\[\(])(V[0-9]+(?:\.[0-9]+)?[GBPR][0-9]*)(?=$|[^a-zA-Z0-9.])", stem, flags=re.IGNORECASE)
    if m_vg:
        return m_vg.group(1).upper()

    # 2) 날짜 형식 버전 감지 (예: 26.03.15, 27.09.25, 2026-03-15, [260315] 등 -> 'YYYY.MM.DD'로 정규화)
    date_ver = extract_date_from_filename(stem)
    if date_ver:
        return date_ver

    # 3) 점이 포함된 일반 버전 숫자 (예: 0.1, 0.1.0, a0.5, a0.2.4, b1.0, 1.8, 2026.1.1 - 단 배수 표기 1.75x 제외)
    m_dot = re.search(
        r"(?:^|[\s_\-\[\(])([ab])?([0-9]+\.[0-9]+(?:\.[0-9]+)*[a-wyz]?)(?=$|[^a-zA-Z0-9.xX가-힣])",
        stem,
        flags=re.IGNORECASE,
    )
    if m_dot:
        ab_prefix = (m_dot.group(1) or "").lower()
        raw_dot = m_dot.group(2)
        if not is_wamtik and re.match(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)*[LP]$", raw_dot):
            raw_dot = raw_dot[:-1]
        return f"{ab_prefix}{raw_dot}" if ab_prefix else f"v{raw_dot}"

    # 4) 폴더/파일명 끝에 대괄호로 표기된 버전 (예: GSM MCCC [2026.1.1], GSM WickedWhims [185k], GM SomeMod [4], [a0.5])
    # 단, 'GSM-[1]', 'GSM_[1]', 'GSM [1]'처럼 폴더 순번만 적힌 경우는 제외
    if not re.match(r"^(?:[\d\-]+[\.\s_\-]*)?(?:GSM|GM|MOD)[\s_\-]*\[\s*\d+\s*\]\s*$", stem, flags=re.IGNORECASE):
        m_bracket_end = re.search(
            r"\[\s*(?:([ab])|(?:v|ver|version)?\.?)\s*([0-9]+(?:\.[0-9]+)*[a-z]?)\s*\]\s*$",
            stem,
            flags=re.IGNORECASE,
        )
        if m_bracket_end:
            b_ab = (m_bracket_end.group(1) or "").lower()
            return f"{b_ab}{m_bracket_end.group(2)}" if b_ab else f"v{m_bracket_end.group(2)}"
    return ""


def label_for_url(url: str) -> str:
    """URL에 해당하는 배포처 라벨을 반환합니다."""
    u_lower = url.lower()
    for dom, label in RELIABLE_DOMAINS:
        if dom in u_lower:
            return label
    parsed = urllib.parse.urlparse(url)
    return parsed.netloc or "공식 배포 페이지"


def normalize_distribution_url(url: str) -> str:
    """검색 결과나 내부 링크에서 불필요한 서픽스(/sitemap, /files/숫자 등)를 정리합니다."""
    url = url.strip().rstrip(".,;'\")>]")
    u_low = url.lower()
    # 디시인사이드 갤러리 게시글 URL은 쿼리 파라미터(id, no)가 필수이므로 보존하여 정규화
    if "dcinside.com" in u_low:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        gid = (qs.get("id") or [""])[0]
        no = (qs.get("no") or [""])[0]
        if gid and no:
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}?id={gid}&no={no}"
        return url.split("?")[0].rstrip("/")
    # LoversLab 및 KemZima 파일 배포 페이지 URL은 끝의 슬래시(/) 보존
    if "loverslab.com/" in u_low or "kemzimamods.com/" in u_low:
        base_ll = url.split("?")[0].rstrip("/")
        return f"{base_ll}/"
    # SimFileShare 다운로드/폴더 URL은 끝의 슬래시(/) 보존
    if "simfileshare.net/" in u_low:
        base_sfs = url.split("?")[0].rstrip("/")
        return f"{base_sfs}/"
    # Google Drive 공유 URL 정규화
    if "drive.google.com" in u_low:
        m_gd = re.search(r"/file/d/([a-zA-Z0-9_-]+)", url)
        if m_gd:
            return f"https://drive.google.com/file/d/{m_gd.group(1)}/view"
        return url
    # Patreon /sitemap 제거
    url = url.split("?")[0].rstrip("/")
    url = re.sub(r"/sitemap/?$", "", url, flags=re.IGNORECASE)
    # CurseForge 개별 파일/갤러리 하위 경로를 모드 메인 페이지로 정규화
    if "curseforge.com/sims4/mods/" in url.lower():
        url = re.sub(r"(/sims4/mods/[^/?#]+)/(?:files|gallery|relations|issues)(?:/.*)?$", r"\1", url, flags=re.IGNORECASE)
    return url


def _clean_pyc_url(raw_bytes: bytes, match: re.Match) -> str:
    """Python .pyc (marshal 포맷) 내부의 ASCII 문자열 길이 바이트를 확인하여 끝에 붙은 바이트코드 문자를 제거합니다."""
    url = match.group(0).decode("ascii", "ignore")
    start = match.start()
    # Python 3 marshal short ascii ('z'=0x7a, 'Z'=0x5a, '\xda', '\xfa', 't'=0x74)
    if start >= 2 and raw_bytes[start - 2] in (0x7A, 0x5A, 0xDA, 0xFA, 0x74):
        expected_len = raw_bytes[start - 1]
        if 10 <= expected_len < len(url):
            url = url[:expected_len]
    else:
        # 길이 바이트가 앞에 없는 경우(문장 중간에 포함된 URL 등), 흔한 marshal 타입 구분자('z', 'T', 'r') 정리
        url = re.sub(r"[zTrg]$", "", url)
    return normalize_distribution_url(url)


def _is_valid_internal_url(url: str, file_name: str) -> bool:
    """파일 내부에서 추출한 URL이 유효한 HTTPS 모드 배포처 URL인지 판별합니다 (일반 HTTP 차단)."""
    if not url or len(url) < 14:
        return False
    u_lower = url.lower()
    if not u_lower.startswith("https://"):
        return False
    if any(u_lower.startswith(prefix) for prefix in IGNORED_INTERNAL_URL_PREFIXES):
        return False
    if u_lower.rstrip("/") in IGNORED_ROOT_URLS:
        return False
    # XML Injector가 의존성(required_mods)으로 박혀있는 다른 모드인 경우 제외
    if "scumbumbomods.com/xml-injector" in u_lower or "curseforge.com/sims4/mods/xml-injector" in u_lower:
        if "xml" not in file_name.lower() and "injector" not in file_name.lower():
            return False
    if not is_valid_https_url(url):
        return False
    parsed = urllib.parse.urlparse(url)
    if not parsed.netloc or "." not in parsed.netloc:
        return False
    return True


def _extract_from_single_ts4script(path: Path) -> Dict[str, Any]:
    """단일 .ts4script (ZIP 아카이브) 내부에서 매니페스트, 모듈명, 내장 URL을 추출합니다."""
    info: Dict[str, Any] = {
        "manifest_name": "",
        "creators": [],
        "urls": [],
        "modules": [],
        "version": "",
    }
    if not path.exists() or not path.is_file():
        return info

    try:
        MAX_TS4SCRIPT_ENTRY_BYTES = 32 * 1024 * 1024  # 단일 엔트리 최대 32MB (압축 폭탄 메모리 고갈 방지)
        byok_max_date = (0, 0, 0)
        with zipfile.ZipFile(path, "r") as z:
            for z_info in z.infolist():
                entry_name = z_info.filename
                if z_info.is_dir():
                    continue
                if entry_name.lower().startswith("sims4_ai_chat_addon/"):
                    dt_tuple = tuple(z_info.date_time[:3])
                    if dt_tuple > byok_max_date:
                        byok_max_date = dt_tuple
                parts = [p for p in entry_name.replace("\\", "/").split("/") if p]
                if parts:
                    top_stem = re.sub(r"\.(pyc|py|txt|yml|yaml|json|cfg|log)$", "", parts[0], flags=re.IGNORECASE)
                    if (
                        top_stem
                        and top_stem.lower() not in GENERIC_INTERNAL_NAMES
                        and not top_stem.startswith("_")
                        and top_stem not in info["modules"]
                    ):
                        info["modules"].append(top_stem)

                if z_info.file_size < 0 or z_info.file_size > MAX_TS4SCRIPT_ENTRY_BYTES:
                    continue

                try:
                    data = z.read(z_info)
                except Exception:
                    continue

                # 1. LlamaLogic ModFileManifest YAML 파싱
                if "modfilemanifest" in entry_name.lower():
                    text = data.decode("utf-8", "ignore")
                    # required_mods 섹션 이전의 본체 메타데이터만 파싱
                    main_part = re.split(r"^required_mods\s*:", text, flags=re.MULTILINE)[0]
                    m_name = re.search(r"^name\s*:\s*(.+)$", main_part, flags=re.MULTILINE)
                    if m_name and not info["manifest_name"]:
                        info["manifest_name"] = html.unescape(m_name.group(1).strip().strip("'\""))

                    m_ver = re.search(r"^version\s*:\s*(.+)$", main_part, flags=re.MULTILINE)
                    if m_ver and not info["version"]:
                        info["version"] = m_ver.group(1).strip().strip("'\"").lstrip("vV")

                    # creators 리스트 추출
                    c_block = re.search(r"^creators\s*:\s*\r?\n((?:\s*-\s*.+\r?\n?)+)", main_part, flags=re.MULTILINE)
                    if c_block:
                        for m_c in re.finditer(r"^\s*-\s*(.+)$", c_block.group(1), flags=re.MULTILINE):
                            c_val = m_c.group(1).strip().strip("'\"")
                            if c_val and c_val not in info["creators"]:
                                info["creators"].append(c_val)

                    for m_u in re.finditer(r"^(?:url|funding_url)\s*:\s*(https?://\S+)", main_part, flags=re.MULTILINE):
                        u_val = normalize_distribution_url(m_u.group(1).strip())
                        if _is_valid_internal_url(u_val, path.name) and u_val not in info["urls"]:
                            info["urls"].append(u_val)
                else:
                    # 2. 일반 .pyc / .py 내부의 URL 스캔
                    if entry_name.lower().endswith((".txt", ".md")) and "license" in entry_name.lower():
                        continue
                    for m in re.finditer(rb"https?://[a-zA-Z0-9./_\-@%&?=]+", data):
                        u_val = _clean_pyc_url(data, m)
                        if _is_valid_internal_url(u_val, path.name) and u_val not in info["urls"]:
                            info["urls"].append(u_val)

                    # 3. ModFileManifest가 없는 핵심 스크립트(.pyc) 내부 버전 상수 보조 추출
                    e_low = entry_name.lower()
                    if e_low.startswith("sims4_ai_chat_addon/") and e_low.endswith(".pyc"):
                        for m_byok in re.finditer(rb"(?<![0-9.])(2\.[0-9]+\.[0-9]+)(?![0-9]|\.[0-9])", data):
                            cand_byok = m_byok.group(1).decode("ascii", "ignore")
                            cur_parts = tuple(int(x) for x in info["version"].split(".") if x.isdigit()) if info["version"] else ()
                            cand_parts = tuple(int(x) for x in cand_byok.split(".") if x.isdigit())
                            if cand_parts > cur_parts:
                                info["version"] = cand_byok
                    elif not info["version"]:
                        if e_low.endswith(("mc_cmd_version.pyc", "mc_utils.pyc", "mc_cmd_center.pyc", "mc_woohoo.pyc")):
                            m_mc = re.search(rb"(?<![0-9.])(202[0-9]\.[0-9]+\.[0-9]+)(?![0-9.])", data)
                            if m_mc:
                                info["version"] = m_mc.group(1).decode("ascii", "ignore")
                        elif "wickedwhims" in e_low and ("version" in e_low or "main" in e_low or "init" in e_low):
                            m_ww = re.search(
                                rb"(?<![a-zA-Z0-9.])v?(1[789][0-9](?:\.[0-9]+|[a-z]))(?![a-zA-Z0-9.])",
                                data,
                                flags=re.IGNORECASE,
                            ) or re.search(
                                rb"(?<![a-zA-Z0-9.])v(1[789][0-9])(?![a-zA-Z0-9.])",
                                data,
                                flags=re.IGNORECASE,
                            )
                            if m_ww:
                                info["version"] = m_ww.group(1).decode("ascii", "ignore")
                        elif "wonderfulwhims" in e_low and ("version" in e_low or "main" in e_low or "init" in e_low):
                            m_wfw = re.search(rb"(?<![a-zA-Z0-9.])v([456789][0-9][a-z]?)(?![a-zA-Z0-9.])", data, flags=re.IGNORECASE)
                            if m_wfw:
                                info["version"] = f"v{m_wfw.group(1).decode('ascii', 'ignore')}"
                        elif e_low.endswith("sims4_ai_chat/config.pyc"):
                            m_ai = re.search(rb"(?<![0-9.])([0-9]+\.[0-9]+\.[0-9]+)(?![0-9.])", data)
                            if m_ai:
                                info["version"] = m_ai.group(1).decode("ascii", "ignore")
                        elif e_low.endswith("ui_cheats/cheat_commands.pyc"):
                            m_ui = re.search(rb"(?<![0-9.])(1\.[3-9][0-9](?:\.[0-9]+)?)(?![0-9.])", data)
                            if m_ui:
                                ui_ver = m_ui.group(1).decode("ascii", "ignore")
                                # Weerbesu의 UI Cheats Extension은 핫픽스(예: 1.59.1)에서도 .ts4script 내부 버전 상수를 '1.59'로 유지하고
                                # 동봉된 UI_Cheats_Extension.package만 재빌드하므로, 패키지 파일이 1.59.1 빌드(15,388,976 bytes)이면 1.59.1로 보정
                                if ui_ver == "1.59":
                                    pkg_sibling = path.parent / "UI_Cheats_Extension.package"
                                    if pkg_sibling.exists() and pkg_sibling.stat().st_size == 15388976:
                                        ui_ver = "1.59.1"
                                info["version"] = ui_ver
                        elif "tmex_belibrary.pyc" in e_low:
                            m_be = re.search(rb"(?<![0-9.])([234]\.[0-9]{1,2}(?:\.[0-9]+)?)(?![0-9.])", data)
                            if m_be:
                                info["version"] = m_be.group(1).decode("ascii", "ignore")
                        elif "tmex_tool" in e_low or "tmex-tool" in e_low:
                            m_tl = re.search(
                                rb"(?:T\.O\.O\.L|TOOL|__version__)[^0-9]{0,16}([12]\.[0-9]{1,2}(?:\.[0-9]+)?)",
                                data,
                                flags=re.IGNORECASE,
                            )
                            if m_tl:
                                info["version"] = m_tl.group(1).decode("ascii", "ignore")
            if info["version"] == "2.5.5" and byok_max_date >= (2026, 11, 21):
                info["version"] = "2.5.5 (핫픽스)"
    except Exception:
        pass

    return info


_DBPF_SLIDER_RESOURCE_TYPES = {
    0x0355E0A6,  # BOND (슬라이더/본 변형)
    0xDB43E069,  # DMap (디폼 맵/슬라이더)
    0x8B18FF6E,  # HotspotControl (CAS 슬라이더 드래그 핫스팟 컨트롤)
    0xC5F6763E,  # SimModifier (CAS 슬라이더/심 모디파이어 정의)
}
_DBPF_CC_RESOURCE_TYPES = {
    0x034AEECB,  # CASP (CAS Part: 헤어/의상/스킨/악세사리/바디 파츠)
    0x015A1849,  # GEOM (3D Sim 메쉬)
    0x01661233,  # MODL / MLOD (오브젝트 3D 메쉬)
    0xC0DB5AE7,  # OBJD (건축/구매 오브젝트 정의)
    0x319E4F1D,  # COBJ (카탈로그 오브젝트)
    0xD5F0F921,  # CWAL (벽지)
    0xB4F762C9,  # CFLR (바닥재)
    0x0354796A,  # TONE (스킨톤)
    0x0355E0A6,  # BOND (슬라이더/본 변형)
    0x025ED6F4,  # SIMO (심 모디파이어/프리셋)
    0xDB43E069,  # DMap (디폼 맵/슬라이더)
    0x8B18FF6E,  # HotspotControl (CAS 슬라이더 드래그 핫스팟 컨트롤)
    0xC5F6763E,  # SimModifier (CAS 슬라이더/심 모디파이어 정의)
    0x9D1AB874,  # Sculpt (얼굴/신체 조형 프리셋)
    0xEAA32ADD,  # CASPreset (CAS 프리셋)
    0x6B20C4F3,  # CLIP (애니메이션/포즈 클립)
}
_DBPF_DATA_OR_GFX_TYPES = {
    0x545AC67A,  # DATA (SimData 바이너리 튜닝)
    0x62ECC59A,  # GFX (Scaleform UI 리소스)
    0x2E75C764,  # GFX 보조 리소스
    0x376840D7,  # GFX 이미지/폰트 리소스
}
_DBPF_STBL_TYPE = 0x220557DA  # STBL (문자열 번역 테이블)


def _extract_from_single_package(path: Path) -> Dict[str, Any]:
    """단일 .package (DBPF 2.1 바이너리) 내부의 XML Tuning 및 ModFileManifest 리소스를 분석합니다."""
    info: Dict[str, Any] = {
        "manifest_name": "",
        "creators": [],
        "urls": [],
        "display_names": [],
        "root_tunings": [],
        "version": "",
        "is_ww_addon": False,
        "is_ww_cas_addon": False,
        "is_ww_animation": False,
        "is_pose_pack": False,
        "has_gameplay_xml": False,
        "has_data_or_gfx_resource": False,
        "has_stbl_resource": False,
        "has_cc_mesh_or_casp_resource": False,
        "has_slider_resource": False,
    }
    if not path.exists() or not path.is_file():
        return info

    try:
        pkg_name_low = path.name.lower()
        is_xml_injector_pkg = ("xml" in pkg_name_low and "injector" in pkg_name_low)
        with open(path, "rb") as fp:
            header = fp.read(96)
            if len(header) < 96 or header[:4] != b"DBPF":
                return info

            idx_count = struct.unpack_from("<I", header, 36)[0]
            idx_offset = struct.unpack_from("<I", header, 64)[0] or struct.unpack_from("<I", header, 40)[0]
            if idx_count == 0 or idx_offset == 0:
                return info

            fp.seek(idx_offset)
            idx_data = fp.read(min(idx_count * 32 + 32, 262144))
            if len(idx_data) < 24:
                return info

            flags = struct.unpack_from("<I", idx_data, 0)[0]
            const_type = struct.unpack_from("<I", idx_data, 4)[0] if (flags & 1) else None
            pos = 4 + sum(4 for b in range(3) if flags & (1 << b))
            entry_size = sum(4 for b in range(3) if not (flags & (1 << b))) + 20

            # 최대 250개의 리소스 엔트리를 빠르게 검사 (대용량 메쉬/텍스처 본문은 건너뜀)
            inspected_xml = 0
            for _ in range(min(idx_count, 250)):
                if pos + entry_size > len(idx_data):
                    break
                res_type = const_type if const_type is not None else struct.unpack_from("<I", idx_data, pos)[0]
                if res_type in _DBPF_CC_RESOURCE_TYPES:
                    info["has_cc_mesh_or_casp_resource"] = True
                if res_type in _DBPF_SLIDER_RESOURCE_TYPES:
                    info["has_slider_resource"] = True
                elif res_type in _DBPF_DATA_OR_GFX_TYPES:
                    info["has_data_or_gfx_resource"] = True
                elif res_type == _DBPF_STBL_TYPE:
                    info["has_stbl_resource"] = True

                vals = struct.unpack_from("<5I", idx_data, pos + entry_size - 20)
                offset, fsize_raw = vals[1], vals[2]
                fsize = fsize_raw & 0x7FFFFFFF
                pos += entry_size

                if inspected_xml >= 60 or fsize < 16 or fsize > 524288:
                    continue

                fp.seek(offset)
                chunk = fp.read(fsize)
                text = ""
                if len(chunk) > 2 and chunk[0] == 0x78 and chunk[1] in (0x01, 0x9C, 0xDA):
                    try:
                        decompressed = zlib.decompress(chunk)
                        stripped = decompressed.lstrip()
                        if stripped.startswith((b"<?xml", b"<I ", b"<M ", b"\xef\xbb\xbf<?xml", b"\xef\xbb\xbf<I ")):
                            text = decompressed.decode("utf-8", "ignore")
                        elif not info["root_tunings"]:
                            # XML이 아닌 CASP(CAS Part) 또는 NameMap 바이너리 리소스에서 파트 이름 추출 (예: XOOX_CO_..., [XOOX] ...)
                            if len(decompressed) >= 30 and 0x18 <= decompressed[0] <= 0x45 and decompressed[1:4] == b"\x00\x00\x00" and decompressed[15:16] == b"\x00":
                                info["has_cc_mesh_or_casp_resource"] = True
                                try:
                                    u16_chunk = decompressed[14:114]
                                    casp_str = u16_chunk.decode("utf-16-le", "ignore").split("\x00")[0]
                                    m_casp = re.match(r"^([A-Za-z0-9_\-\[\]\s]{4,60})", casp_str)
                                    if m_casp and ("_" in m_casp.group(1) or "[" in m_casp.group(1)):
                                        info["root_tunings"].append(m_casp.group(1).strip())
                                except Exception:
                                    pass
                            elif decompressed[:4] == b"\x01\x00\x00\x00":
                                for m_nm in re.finditer(rb"(\[[A-Za-z0-9_\-\s]{2,25}\]\s*[A-Za-z0-9_\-\s]{3,40})", decompressed[:512]):
                                    nm_str = m_nm.group(1).decode("utf-8", "ignore").strip()
                                    if nm_str not in info["root_tunings"]:
                                        info["root_tunings"].append(nm_str)
                    except Exception:
                        pass
                elif chunk.lstrip().startswith((b"<?xml", b"<I ", b"<M ", b"\xef\xbb\xbf<?xml", b"\xef\xbb\xbf<I ")):
                    text = chunk.decode("utf-8", "ignore")

                if not text:
                    continue

                inspected_xml += 1

                # 1. LlamaLogic ModFileManifest XML 스니펫 파싱
                if "ModFileManifest" in text or "llamalogic:manifest" in text:
                    info["has_gameplay_xml"] = True
                    main_xml = text.split('<L n="required_mods">')[0]
                    m_n = re.search(r'<T n="name">([^<]+)</T>', main_xml)
                    if m_n and not info["manifest_name"]:
                        info["manifest_name"] = html.unescape(m_n.group(1).strip())

                    m_v = re.search(r'<T n="version">([^<]+)</T>', main_xml)
                    if m_v and not info["version"]:
                        v_candidate = html.unescape(m_v.group(1).strip()).lstrip("vV")
                        if not re.match(r"^[0-9]+(?:\.[0-9]+)?[xX]$", v_candidate):
                            info["version"] = v_candidate

                    m_c_block = re.search(r'<L n="creators">(.*?)</L>', main_xml, flags=re.DOTALL)
                    if m_c_block:
                        for c in re.findall(r"<T>([^<]+)</T>", m_c_block.group(1)):
                            c_clean = html.unescape(c.strip())
                            if c_clean and c_clean not in info["creators"]:
                                info["creators"].append(c_clean)

                    for u in re.findall(r'<T n="(?:url|funding_url)">(https?://[^<]+)</T>', main_xml):
                        u_clean = normalize_distribution_url(html.unescape(u.strip()))
                        if _is_valid_internal_url(u_clean, path.name) and u_clean not in info["urls"]:
                            info["urls"].append(u_clean)
                    continue

                # 2. XML Injector 의존성 스니펫(타 모드가 XML Injector를 호출하기 위해 동봉한 리소스) 제외
                if not is_xml_injector_pkg and re.search(
                    r'<I\b[^>]*(?:\bc=["\']XmlInjector["\']|\bm=["\']xml_injector(?:\.[^"\']*)?["\'])',
                    text,
                    flags=re.IGNORECASE,
                ):
                    info["has_gameplay_xml"] = True
                    continue

                # 3. WickedWhims CAS / Animation 애드온 및 일반 PosePack 스니펫 감지
                is_this_xml_ww_cas = False
                is_this_xml_pose = False
                if any(
                    tag in text
                    for tag in (
                        "WickedWhimsAnimationPackage",
                        "wickedwhims_animations",
                        "wickedwhims_dance_animations",
                        '<T n="animation_author">',
                        '<T n="animation_raw_display_name">',
                    )
                ):
                    info["is_ww_animation"] = True
                    info["is_ww_addon"] = True
                    info["has_gameplay_xml"] = True
                elif any(
                    tag in text
                    for tag in (
                        "WickedWhimsCASPartsPackage",
                        "wickedwhims_cas_parts",
                    )
                ):
                    info["is_ww_addon"] = True
                    info["is_ww_cas_addon"] = True
                    is_this_xml_ww_cas = True
                elif re.search(
                    r'\bc=["\']PosePack["\']|\bm=["\'](?:andrew_)?pose_?player',
                    text,
                    flags=re.IGNORECASE,
                ):
                    info["is_pose_pack"] = True
                    is_this_xml_pose = True

                if not is_this_xml_ww_cas and not is_this_xml_pose:
                    info["has_gameplay_xml"] = True

                # 4. 루트 <I ... n="Creator:TuningName"> 식별자 추출
                for m_root in re.finditer(r'<I\b[^>]*\bn="([^"]+)"', text):
                    rt = html.unescape(m_root.group(1).strip())
                    if not is_xml_injector_pkg and (
                        "xmlinjector" in rt.lower() or "xml_injector" in rt.lower()
                    ):
                        continue
                    if rt and rt not in info["root_tunings"]:
                        info["root_tunings"].append(rt)

                # 4. 명시적 제작자(author/creator) 태그 추출
                for m_auth in re.finditer(
                    r'<T n="(?:cas_part_author|animation_author|author_name|creator_name)">([^<]+)</T>',
                    text,
                ):
                    a_val = html.unescape(m_auth.group(1).strip())
                    if a_val and a_val not in info["creators"]:
                        info["creators"].append(a_val)

                # 5. 명시적 표시 이름(display_name/group) 추출
                for m_disp in re.finditer(
                    r'<T n="(?:cas_part_raw_display_name|cas_part_group|animation_raw_display_name|raw_display_name)">([^<]+)</T>',
                    text,
                ):
                    d_val = html.unescape(m_disp.group(1).strip())
                    if d_val and d_val not in info["display_names"]:
                        info["display_names"].append(d_val)

                # 6. XML 내부 주석/필드의 배포처 URL 추출
                for m_u in re.finditer(r"https?://[a-zA-Z0-9./_\-@%&?=]+", text):
                    u_val = normalize_distribution_url(m_u.group(0))
                    if _is_valid_internal_url(u_val, path.name) and u_val not in info["urls"]:
                        info["urls"].append(u_val)
    except Exception:
        pass

    return info


def _parse_tuning_and_module_clues(root_tunings: List[str], modules: List[str]) -> Tuple[str, str]:
    """루트 튜닝 이름(예: 'Spent:UsedCondom_Full', 'lotharihoe:SimSpawnOverhaul_...', 'Lumpinou_SkillDisablingMod_Trait_...')과
    스크립트 모듈명(예: 'Spent_Cumshine', 'thepancake1_removesimsfromconvos')에서
    제작자명과 모드명 단서를 추출합니다.
    """
    inferred_creator = ""
    inferred_mod = ""

    # 1. 루트 튜닝 이름 우선 분석 (CamelCase가 보존되어 있어 단어 분리에 유리함)
    for rt in root_tunings:
        if "xmlinjector" in rt.lower().replace("_", ""):
            continue
        # 패턴 A: 'Creator:ModName_...' (예: 'Spent:UsedCondom_Full', 'lotharihoe:SimSpawnOverhaul_...', 'Sopor:BODY_TOP_FEMALE')
        if ":" in rt:
            prefix, rest = rt.split(":", 1)
            prefix_clean = prefix.strip()
            if prefix_clean.lower() not in ("llamalogic", "ww") and len(prefix_clean) >= 2:
                if not inferred_creator:
                    inferred_creator = prefix_clean
                rest_first = rest.split(":")[0].split("_")[0].strip()
                if (
                    not inferred_mod
                    and rest_first
                    and rest_first.lower() not in ("body", "top", "bottom", "female", "male", "buff", "loot", "testset", "wickedwhimsanimations")
                ):
                    inferred_mod = split_camel_case(rest_first)
                break

        # 패턴 B: '..._ByCreator' 또는 '..._By_Creator' (예: 'RestrictedRomance30_ByPolarbearsims')
        by_match = re.search(r"_by_?([a-zA-Z0-9]+)$", rt, flags=re.IGNORECASE)
        if by_match and not inferred_creator:
            inferred_creator = by_match.group(1)

        # 패턴 C: 'Creator_ModName_...' (예: 'Lumpinou_SkillDisablingMod_Trait_NoMischief', 'Spent_CumQueenAspiration_...')
        if "_" in rt:
            parts = rt.split("_")
            first = parts[0].strip()
            if (
                first.lower() not in (
                    "buff", "loot", "trait", "mixer", "si", "sim", "sims", "sims4",
                    "tyae", "broadcaster", "client", "service", "servicenpc", "desk",
                    "situation", "template", "phone", "cheat", "idle", "object",
                    "objects", "autonomous", "interaction", "interactions", "career",
                )
                and len(first) >= 3
            ):
                if not inferred_creator:
                    inferred_creator = first
                if len(parts) >= 2 and not inferred_mod:
                    second = parts[1].strip()
                    if first.lower() == "lumpinou" and second.upper() == "MP":
                        inferred_mod = "Mood Pack Mod"
                    elif first.lower() == "lumpinou" and second.upper() == "RTR":
                        inferred_mod = "Road To Romance"
                    elif second.lower() not in (
                        "buff", "loot", "trait", "shared", "testset", "simpicker",
                        "piemenu", "manageworkoutfit", "chatting",
                    ):
                        inferred_mod = split_camel_case(second)

    # 2. 스크립트 모듈명 보조 분석 (예: 'Spent_Cumshine', 'thepancake1_removesimsfromconvos', 'roburky_fitness')
    non_creator_module_words = GENERIC_INTERNAL_NAMES | {
        "sims4", "sims", "ts4", "mod", "simulation", "career", "regenerate",
        "interaction", "interactions", "ui", "cas", "autonomy", "story",
    }
    for mod_name in modules:
        if "_" in mod_name:
            raw_parts = [p for p in mod_name.split("_") if p]
            # 첫 단어가 일반 게임 용어('sims4', 'simulation' 등)인 경우 제작자명이 아니라 모드 이름 전체임
            if raw_parts and raw_parts[0].lower() in non_creator_module_words:
                rest_parts = [p for p in raw_parts if p.lower() not in GENERIC_INTERNAL_NAMES]
                if rest_parts and not inferred_mod:
                    inferred_mod = " ".join(split_camel_case(p) for p in rest_parts)
                continue

            parts = [p for p in raw_parts if p.lower() not in GENERIC_INTERNAL_NAMES]
            if len(parts) >= 2:
                if not inferred_creator:
                    inferred_creator = parts[0]
                mod_from_module = " ".join(split_camel_case(p) for p in parts[1:])
                if mod_from_module and (
                    not inferred_mod or mod_from_module.lower() not in inferred_mod.lower()
                ):
                    inferred_mod = mod_from_module
                break
        elif not inferred_mod and mod_name.lower() not in GENERIC_INTERNAL_NAMES:
            inferred_mod = split_camel_case(mod_name)

    if inferred_creator.strip().lower() == "tmex":
        inferred_creator = "TwistedMexi"

    return inferred_creator, inferred_mod


_MOD_META_CACHE_LOCK = threading.Lock()
_MOD_META_CACHE: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
_CATALOG_CACHE_LOCK = threading.Lock()
_COMPILED_CATALOG_LEN = -1
_COMPILED_CATALOG_ITEMS: List[Tuple[Dict[str, Any], List[Tuple[str, str]]]] = []


def _sanitize_catalog_item(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """카탈로그 항목의 링크 및 오버레이 URL을 검증하여 차단 도메인(예: modsfire)을 제거합니다."""
    if not isinstance(item, dict):
        return None

    item_name = item.get("name") or item.get("mod_title") or ""
    raw_links = item.get("links") or []
    raw_paid_links = item.get("paid_links") or []
    raw_overlays = item.get("post_install_overlays") or []

    def _filter_links(links_seq: Any) -> Tuple[List[Any], bool]:
        kept: List[Any] = []
        changed = False
        for lk in links_seq:
            u = str(lk[2]) if isinstance(lk, (list, tuple)) and len(lk) >= 3 else ""
            if not is_allowed_download_url(u):
                log_security_warning(
                    f"[카탈로그 로딩 차단] 허용되지 않는 도메인 링크를 제외했습니다: name={item_name!r} | url={u!r}"
                )
                changed = True
                continue
            kept.append(lk)
        return kept, changed

    safe_links, links_changed = _filter_links(raw_links)
    safe_paid_links, paid_changed = _filter_links(raw_paid_links)

    safe_overlays: List[Dict[str, Any]] = []
    overlays_changed = False
    for ov in raw_overlays:
        u = str(ov.get("url") or "") if isinstance(ov, dict) else ""
        if not is_allowed_download_url(u):
            log_security_warning(
                f"[카탈로그 로딩 차단] 허용되지 않는 도메인 오버레이를 제외했습니다: name={item_name!r} | url={u!r}"
            )
            overlays_changed = True
            continue
        safe_overlays.append(ov)

    if (raw_links or raw_paid_links) and not safe_links and not safe_paid_links:
        log_security_warning(
            f"[카탈로그 로딩 차단] 유효한 다운로드 링크가 없어 카탈로그 항목을 목록에서 제외합니다: name={item_name!r}"
        )
        return None

    if not (links_changed or paid_changed or overlays_changed):
        return item

    sanitized = dict(item)
    if "links" in item:
        sanitized["links"] = safe_links
    if "paid_links" in item:
        sanitized["paid_links"] = safe_paid_links
    if "post_install_overlays" in item:
        sanitized["post_install_overlays"] = safe_overlays
    return sanitized


def _get_compiled_catalog() -> List[Tuple[Dict[str, Any], List[Tuple[str, str]]]]:
    """KNOWN_CATALOG 키워드를 소문자/정규화 형태로 사전 컴파일하여 반복 정규식 치환 비용을 제거합니다."""
    global _COMPILED_CATALOG_LEN, _COMPILED_CATALOG_ITEMS
    cur_len = len(KNOWN_CATALOG)
    if _COMPILED_CATALOG_LEN == cur_len and _COMPILED_CATALOG_ITEMS:
        return _COMPILED_CATALOG_ITEMS

    with _CATALOG_CACHE_LOCK:
        cur_len = len(KNOWN_CATALOG)
        if _COMPILED_CATALOG_LEN == cur_len and _COMPILED_CATALOG_ITEMS:
            return _COMPILED_CATALOG_ITEMS
        compiled: List[Tuple[Dict[str, Any], List[Tuple[str, str]]]] = []
        for item in KNOWN_CATALOG:
            sanitized_item = _sanitize_catalog_item(item)
            if sanitized_item is None:
                continue
            kw_pairs: List[Tuple[str, str]] = []
            for kw in sanitized_item["keywords"]:
                kw_lower = kw.lower()
                clean_kw = re.sub(r"[^a-zA-Z0-9가-힣]", "", kw_lower)
                kw_pairs.append((kw_lower, clean_kw))
            compiled.append((sanitized_item, kw_pairs))
        _COMPILED_CATALOG_ITEMS = compiled
        _COMPILED_CATALOG_LEN = cur_len
        return compiled


def is_ww_animation_package(file_path: Path) -> bool:
    """지정된 파일이 WickedWhims 애니메이션 패키지(.package)인지 카탈로그 및 바이너리 메타데이터로 판별합니다."""
    if not file_path or Path(file_path).suffix.lower() != ".package":
        return False
    p = Path(file_path)
    cat = check_known_catalog(p.name)
    if cat and cat.get("is_ww_animation"):
        return True
    meta = extract_mod_file_metadata(str(p))
    return bool(meta.get("is_ww_animation"))


def is_plain_cc_or_pose_package(file_path: Path, check_root_cc: bool = False) -> bool:
    """지정된 .package 파일이 업데이트 대상이 아닌 단순 외형/건축/포즈 CC 또는 WW 바디 파츠 CC인지 판별합니다.
    - WW 바디 파츠 CC(WickedWhimsCASPartsPackage, 애니메이션 아님)는 폴더와 무관하게 True 반환
    - check_root_cc=True(정리 안 된 Mods 루트 및 WW 폴더 루트 등)일 때는 일반 포즈팩(PosePack) 및
      게임플레이 XML/매니페스트/번역/UI 리소스가 전혀 없는 순수 외형·건축 CC도 True 반환
    """
    if not file_path or Path(file_path).suffix.lower() != ".package":
        return False
    p = Path(file_path)
    p_low = p.name.lower()

    if check_known_catalog(p.name):
        return False

    if p.with_suffix(".ts4script").exists():
        return False

    meta = extract_mod_file_metadata(str(p))
    if meta.get("is_ww_animation"):
        return False

    if meta.get("is_ww_cas_addon") and not meta.get("has_gameplay_xml"):
        return True

    # 순수 CAS 슬라이더(.package: BOND/DMap/HotspotControl/SimModifier 포함, 게임플레이·UI·번역 리소스 없음)는
    # PRIO 등 우선순위/모드 폴더에 있더라도 업데이터 대상에서 제외
    if (
        meta.get("has_slider_resource")
        and not meta.get("has_gameplay_xml")
        and not meta.get("has_data_or_gfx_resource")
        and not meta.get("has_stbl_resource")
        and not meta.get("manifest_name")
        and not meta.get("urls")
    ):
        return True

    if not check_root_cc:
        return False

    if any(
        kw in p_low
        for kw in (
            "!wamtik", "_wamtik", "한글", "번역", "한패", "korean", "_kor",
            "override", "오버라이드",
        )
    ):
        return False

    if meta.get("is_pose_pack") and not meta.get("has_gameplay_xml"):
        return True

    if meta.get("has_gameplay_xml") or meta.get("manifest_name") or meta.get("urls"):
        return False

    if meta.get("has_cc_mesh_or_casp_resource"):
        return True

    if meta.get("has_data_or_gfx_resource") or meta.get("has_stbl_resource"):
        return False

    return True


def extract_mod_file_metadata(file_path: Optional[str]) -> Dict[str, Any]:
    """지정된 .package 또는 .ts4script 파일(및 동일 폴더의 짝 파일) 내부를 분석하여
    제작자명, 모드명, 버전, 내장 공식 배포 URL, 튜닝/모듈 식별자를 반환합니다.
    (동일 파일 mtime/size 기준 스레드 안전 메모리 캐싱으로 중복 압축 해제를 방지합니다.)
    """
    empty_result: Dict[str, Any] = {
        "has_metadata": False,
        "manifest_name": "",
        "creators": [],
        "inferred_creator": "",
        "inferred_mod": "",
        "display_names": [],
        "urls": [],
        "version": "",
        "binary_version": "",
        "root_tunings": [],
        "modules": [],
        "is_ww_addon": False,
        "is_ww_cas_addon": False,
        "is_ww_animation": False,
        "is_pose_pack": False,
        "has_gameplay_xml": False,
        "has_data_or_gfx_resource": False,
        "has_stbl_resource": False,
        "has_cc_mesh_or_casp_resource": False,
        "has_slider_resource": False,
    }
    if not file_path:
        return empty_result

    p = Path(file_path)
    try:
        if not p.exists() or not p.is_file():
            return empty_result
        st = p.stat()
        cache_key = (
            str(p.resolve()),
            int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))),
            int(st.st_size),
        )
    except OSError:
        return empty_result

    with _MOD_META_CACHE_LOCK:
        cached = _MOD_META_CACHE.get(cache_key)
        if cached is not None:
            return copy.deepcopy(cached)

    result = _extract_mod_file_metadata_uncached(p)

    with _MOD_META_CACHE_LOCK:
        if len(_MOD_META_CACHE) >= 512:
            _MOD_META_CACHE.clear()
        _MOD_META_CACHE[cache_key] = copy.deepcopy(result)

    return result


def _extract_mod_file_metadata_uncached(p: Path) -> Dict[str, Any]:
    """실제 바이너리/아카이브 메타데이터 추출 구현부."""
    result: Dict[str, Any] = {
        "has_metadata": False,
        "manifest_name": "",
        "creators": [],
        "inferred_creator": "",
        "inferred_mod": "",
        "display_names": [],
        "urls": [],
        "version": "",
        "binary_version": "",
        "root_tunings": [],
        "modules": [],
        "is_ww_addon": False,
        "is_ww_cas_addon": False,
        "is_ww_animation": False,
        "is_pose_pack": False,
        "has_gameplay_xml": False,
        "has_data_or_gfx_resource": False,
        "has_stbl_resource": False,
        "has_cc_mesh_or_casp_resource": False,
        "has_slider_resource": False,
    }

    suffix = p.suffix.lower()
    pkg_info: Dict[str, Any] = {}
    scr_info: Dict[str, Any] = {}

    if suffix == ".package":
        pkg_info = _extract_from_single_package(p)
        # 1) 동일 파일명(stem)의 .ts4script가 같은 폴더에 있는지 확인
        sibling_scr = p.with_suffix(".ts4script")
        if not sibling_scr.exists():
            # _Tuning / _Package 등 접미사 차이 보정
            alt_stem = re.sub(r"[_\-\s]*(tuning|package)$", "", p.stem, flags=re.IGNORECASE)
            for cand in p.parent.glob("*.ts4script"):
                if cand.stem.lower().startswith(alt_stem.lower()[:8]):
                    sibling_scr = cand
                    break
        if sibling_scr.exists():
            scr_info = _extract_from_single_ts4script(sibling_scr)

        # 2) 만약 메쉬 전용 .package 파일이라 내부 리소스가 전혀 없다면, 파일명 앞부분(최소 10글자)이 완전히 동일한 형제 .package에서만 참조
        # (MOD, CAS 등 공용 폴더에 있는 다른 제작자의 모드를 잘못 읽어오는 현상 원천 차단)
        if (
            not pkg_info.get("manifest_name")
            and not pkg_info.get("creators")
            and not pkg_info.get("root_tunings")
            and not pkg_info.get("urls")
            and len(p.stem) >= 10
        ):
            prefix_match = p.stem.lower()[:10]
            sibling_pkgs = [
                sp for sp in sorted(p.parent.glob("*.package"))
                if sp != p and sp.stem.lower().startswith(prefix_match)
            ]
            for sp in sibling_pkgs[:2]:
                sp_info = _extract_from_single_package(sp)
                if sp_info.get("creators") or sp_info.get("urls") or sp_info.get("root_tunings"):
                    pkg_info = {**sp_info, "is_ww_animation": False}
                    break

    elif suffix == ".ts4script":
        scr_info = _extract_from_single_ts4script(p)
        sibling_pkg = p.with_suffix(".package")
        if not sibling_pkg.exists():
            alt_stem = re.sub(r"[_\-\s]*(scripts|script)$", "", p.stem, flags=re.IGNORECASE)
            for cand in p.parent.glob("*.package"):
                if cand.stem.lower().startswith(alt_stem.lower()[:8]):
                    sibling_pkg = cand
                    break
        if sibling_pkg.exists():
            pkg_info = _extract_from_single_package(sibling_pkg)
        if not pkg_info.get("urls") and not scr_info.get("urls") and len(p.stem) >= 12:
            prefix_match = p.stem.lower()[:12]
            for sp in sorted(p.parent.glob("*.package"), key=lambda x: len(x.name))[:3]:
                if sp != sibling_pkg and sp.stem.lower().startswith(prefix_match):
                    sp_info = _extract_from_single_package(sp)
                    if sp_info.get("urls") or sp_info.get("manifest_name"):
                        pkg_info = sp_info
                        break

    # 추출된 정보 병합
    result["manifest_name"] = pkg_info.get("manifest_name") or scr_info.get("manifest_name") or ""
    raw_merged_ver = (pkg_info.get("version") or scr_info.get("version") or "").strip()
    result["version"] = (
        raw_merged_ver
        if re.match(r"^V\d+G\d+$", raw_merged_ver, flags=re.IGNORECASE)
        else raw_merged_ver.lstrip("vV")
    )
    if result["version"]:
        result["binary_version"] = result["version"]
    result["is_ww_addon"] = bool(pkg_info.get("is_ww_addon"))
    result["is_ww_cas_addon"] = bool(pkg_info.get("is_ww_cas_addon"))
    result["is_ww_animation"] = bool(pkg_info.get("is_ww_animation"))
    result["is_pose_pack"] = bool(pkg_info.get("is_pose_pack"))
    result["has_gameplay_xml"] = bool(pkg_info.get("has_gameplay_xml") or scr_info.get("modules"))
    result["has_data_or_gfx_resource"] = bool(pkg_info.get("has_data_or_gfx_resource"))
    result["has_stbl_resource"] = bool(pkg_info.get("has_stbl_resource"))
    result["has_cc_mesh_or_casp_resource"] = bool(pkg_info.get("has_cc_mesh_or_casp_resource"))
    result["has_slider_resource"] = bool(pkg_info.get("has_slider_resource"))

    for c in (pkg_info.get("creators", []) + scr_info.get("creators", [])):
        if c and c not in result["creators"]:
            result["creators"].append(c)

    for u in (pkg_info.get("urls", []) + scr_info.get("urls", [])):
        if u and u not in result["urls"]:
            result["urls"].append(u)

    result["display_names"] = pkg_info.get("display_names", [])[:3]
    result["root_tunings"] = pkg_info.get("root_tunings", [])[:5]
    result["modules"] = scr_info.get("modules", [])[:5]

    if not result["version"] and scr_info.get("modules"):
        for mod_name_entry in scr_info.get("modules", [])[:5]:
            m_rpo_mod_ver = re.match(r"^Lumpinou_RPO(\d+)_", str(mod_name_entry or ""), flags=re.IGNORECASE)
            if m_rpo_mod_ver:
                result["version"] = m_rpo_mod_ver.group(1)
                result["binary_version"] = m_rpo_mod_ver.group(1)
                break

    inf_creator, inf_mod = _parse_tuning_and_module_clues(result["root_tunings"], result["modules"])

    # 파일명 자체에 명시된 [제작자], 모드명, 버전(예: v4, v1.1) 및 카탈로그 매칭 정보로 누락 필드 보완
    fn_ver_str = extract_version_from_filename(p.name)
    if not result["version"] and fn_ver_str:
        result["version"] = fn_ver_str.lstrip("vV")
    if not result["version"] and suffix == ".ts4script" and sibling_pkg.exists():
        sib_ver_str = extract_version_from_filename(sibling_pkg.name)
        if sib_ver_str:
            result["version"] = sib_ver_str.lstrip("vV")
    if not result["version"] and p.name.lower().startswith("mc_") and (p.parent / "mc_cmd_center.ts4script").exists():
        mc_core_info = _extract_from_single_ts4script(p.parent / "mc_cmd_center.ts4script")
        if mc_core_info.get("version"):
            result["version"] = mc_core_info["version"].lstrip("vV")
            result["binary_version"] = result["version"]
    if (
        not result["version"]
        and "heightslidercompatibility" in p.name.lower()
        and p.suffix.lower() == ".ts4script"
        and not extract_version_from_filename(p.name)
    ):
        result["version"] = "1"
        result["binary_version"] = "1"

    fn_bracket = re.search(r"\[([^\]]+)\]", p.stem)
    m_by_fn = re.search(r"[\s_]by[\s_]*([a-zA-Z0-9_-]+)$", p.stem, flags=re.IGNORECASE)
    explicit_fn_creator = bool(fn_bracket or m_by_fn)
    fn_creator = (
        fn_bracket.group(1).strip()
        if fn_bracket
        else (m_by_fn.group(1).strip() if m_by_fn else "")
    )
    if m_by_fn and not fn_bracket:
        fn_title_raw = re.sub(r"\s+", " ", p.stem.replace("_", " ")).strip()
    else:
        fn_title_raw = re.sub(r"\[[^\]]+\]", " ", p.stem) if fn_bracket else p.stem
        fn_title_raw = re.sub(r"(?:[\s_\-]|^)(?:v|ver|version)\s*[0-9]+(?:\.[0-9]+)*[a-z0-9]*\b", " ", fn_title_raw, flags=re.IGNORECASE)
        fn_title_raw = re.sub(r"\s+", " ", fn_title_raw).strip(" _-!")

    non_creator_prefixes = GENERIC_INTERNAL_NAMES | {
        "more", "less", "ui", "cas", "no", "better", "auto", "custom",
        "extra", "new", "all", "fix", "fixed", "higher", "harder", "improved",
        "personality", "sims", "restricted",
    }
    if not fn_creator and "_" in p.stem:
        u_parts = [pt.strip() for pt in p.stem.split("_") if pt.strip()]
        if len(u_parts) >= 2 and u_parts[0].lower() not in non_creator_prefixes:
            fn_creator = "NV Games" if u_parts[0].upper() == "NV" else u_parts[0]
            fn_title_raw = " ".join(u_parts[1:])

    m_rpo = re.match(
        r"^Lumpinou_RPO_Collection_(M\d+)_(.+?)(?:_REQUIRED)?(?:_v[0-9.]+[a-z]?)?$",
        p.stem,
        flags=re.IGNORECASE,
    )
    if m_rpo:
        rpo_sub = split_camel_case(m_rpo.group(2).replace("_", " "))
        result["manifest_name"] = f"RPO {m_rpo.group(1).upper()} {rpo_sub}"

    cat_match = check_known_catalog(
        p.name,
        is_ww_animation_hint=bool(pkg_info.get("is_ww_animation")),
    ) or (
        check_known_catalog(p.parent.name) if "mccc" in p.parent.name.lower() else None
    )
    if cat_match:
        if cat_match.get("creator"):
            result["creators"] = [cat_match["creator"]]
        if (
            cat_match.get("mod_title")
            and not cat_match.get("is_ww_animation")
            and (not result["manifest_name"] or cat_match.get("override_mod_title"))
        ):
            result["manifest_name"] = cat_match["mod_title"]
        if cat_match.get("version") and (not result["version"] or result["version"] == "4.04"):
            if result["version"] == "4.04":
                result["binary_version"] = ""
            result["version"] = cat_match["version"]
        if cat_match.get("candidate_links"):
            if result["urls"] and cat_match.get("is_ww_animation"):
                for lk in cat_match["candidate_links"]:
                    if lk[2] not in result["urls"]:
                        result["urls"].append(lk[2])
            else:
                result["urls"] = [link[2] for link in cat_match["candidate_links"]]

    if result.get("creators"):
        result["creators"] = [
            "TwistedMexi" if str(c).strip().lower() == "tmex" else c
            for c in result["creators"]
        ]

    result["inferred_creator"] = (
        result["creators"][0]
        if result["creators"]
        else (fn_creator if explicit_fn_creator else (inf_creator or fn_creator))
    )
    if result["inferred_creator"].strip().lower() == "tmex":
        result["inferred_creator"] = "TwistedMexi"
    result["inferred_mod"] = (
        result["manifest_name"]
        or (result["display_names"][0] if result["display_names"] else "")
        or (fn_title_raw if explicit_fn_creator and fn_title_raw else "")
        or inf_mod
        or fn_title_raw
    )

    result["has_metadata"] = any([
        result["manifest_name"],
        result["creators"],
        result["inferred_creator"],
        result["inferred_mod"],
        result["urls"],
        result["root_tunings"],
        result["modules"],
    ])
    return result


def split_camel_case(text: str) -> str:
    """CamelCase 문자열(예: RemoveSimsFromConversation, ChatPackv2BabiesFamily)을 공백으로 분리합니다."""
    text = re.sub(r"(?<=[a-zA-Z])(?:v|ver)[0-9]+(?:\.[0-9]+)*", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    return re.sub(r"\s+", " ", text).strip()


def check_known_catalog(
    raw_name: str,
    rpo_channel: Optional[str] = None,
    ww_channel: Optional[str] = None,
    pep_channel: Optional[str] = None,
    is_ww_animation_hint: bool = False,
) -> Optional[Dict[str, Any]]:
    """핵심 코어 모드 카탈로그(MCCC, WickedWhims 본체, WW 애니메이션, 바람별 한글화 등)와 정확히 일치하는지 확인합니다."""
    if not raw_name:
        return None
    name_nfc = unicodedata.normalize("NFC", str(raw_name)).strip()
    name_lower = name_nfc.lower()
    name_collapsed = collapse_dotted_acronyms(name_nfc).lower()
    clean = re.sub(r"[^a-zA-Z0-9가-힣]", "", name_lower)
    clean_collapsed = re.sub(r"[^a-zA-Z0-9가-힣]", "", name_collapsed)
    rpo_mode = str(rpo_channel or "").strip().lower()
    ww_mode = str(ww_channel or "").strip().lower()
    pep_mode = str(pep_channel or "").strip().lower()

    def _build_catalog_hit(item: Dict[str, Any]) -> Dict[str, Any]:
        is_rpo_free = (
            item.get("name") == "Relationship & Pregnancy Overhaul (RPO Collection)"
            and (rpo_mode == "free" or not item.get("is_early_access"))
        )
        is_ww_paid = (
            item.get("name") == "WickedWhims"
            and ww_mode == "paid"
        )
        is_pep_paid = (
            item.get("name") == "Perverted Expansion Pack"
            and pep_mode == "paid"
        )
        if is_rpo_free:
            links = item.get("free_links") or item.get("links") or []
            resolved_ver = item.get("free_version", item.get("version", ""))
            resolved_paid = bool(item.get("is_paid", False))
            resolved_ea = False
            resolved_notes = "무료 공개 배포판 기준 버전 비교 및 자동 업데이트 활성화"
        elif is_ww_paid:
            links = item.get("paid_links") or item.get("links") or []
            resolved_ver = item.get("paid_version", item.get("version", ""))
            resolved_paid = True
            resolved_ea = True
            resolved_notes = "선배포(Patreon) 버전 · 수동 다운로드 안내 (WickedWhims v187.18)"
        elif is_pep_paid:
            links = item.get("paid_links") or item.get("links") or []
            resolved_ver = item.get("paid_version", item.get("version", ""))
            resolved_paid = True
            resolved_ea = True
            resolved_notes = "선배포 버전 · 수동 다운로드 안내 (Perverted Expansion Pack v4.9.0)"
        else:
            links = item.get("links") or []
            resolved_ver = item.get("version", "")
            resolved_paid = bool(item.get("is_paid", False))
            resolved_ea = bool(item.get("is_early_access", False))
            resolved_notes = item.get("release_notes", "")
        return {
            "found": True,
            "primary_url": links[0][2] if links else "",
            "source_name": links[0][0] if links else "미출시 모드",
            "candidate_links": links,
            "matched_catalog": item["name"],
            "creator": item.get("creator", ""),
            "hide_creator": bool(item.get("hide_creator", False)),
            "mod_title": item.get("mod_title", item["name"]),
            "override_mod_title": bool(item.get("override_mod_title", False)),
            "version": resolved_ver,
            "is_paid": resolved_paid,
            "is_early_access": resolved_ea,
            "is_unreleased": bool(item.get("is_unreleased", False)),
            "is_ww_animation": bool(item.get("is_ww_animation", False)),
            "requires_option_modal": bool(item.get("requires_option_modal", False)),
            "option_modal_mode": item.get("option_modal_mode", ""),
            "option_modal_prompt": item.get("option_modal_prompt", ""),
            "option_presets": list(item.get("option_presets") or []),
            "optional_addons": list(item.get("optional_addons") or []),
            "preferred_archive_name": item.get("preferred_archive_name", ""),
            "only_include_names": list(item.get("only_include_names") or []),
            "post_install_overlays": list(item.get("post_install_overlays") or []),
            "release_notes": resolved_notes,
            "query": raw_name,
        }

    for item, kw_pairs in _get_compiled_catalog():
        item_name = item.get("name", "")
        for kw_lower, clean_kw in kw_pairs:
            kw_matched = (
                kw_lower in name_lower
                or kw_lower in name_collapsed
                or (len(clean_kw) >= 6 and (clean_kw in clean or clean_kw in clean_collapsed))
            )
            if not kw_matched:
                continue
            if kw_lower == "objectives.package":
                raw_tail = name_lower.rsplit("›", 1)[-1].strip()
                leaf_low = Path(raw_tail.replace("\\", "/")).name.strip()
                if leaf_low not in ("objectives.package", "objectives"):
                    continue
            if item_name == "파이 메뉴 정렬 모드":
                leaf_low = Path(name_lower.replace("\\", "/")).name.strip()
                is_exact_sorter_file = bool(
                    re.fullmatch(
                        r"[!_~\s]*(?:\[[^\]]+\]\s*)?sorter(?:[\s_-]*v\d+(?:\.\d+)*)?(?:\.(?:package|ts4script|zip|rar|7z))?",
                        leaf_low,
                    )
                )
                is_explicit_baram = any(
                    tok in name_lower
                    for tok in ("파이 메뉴", "파이메뉴", "222905723480", "바람별", "wamtik")
                )
                if not (is_exact_sorter_file or is_explicit_baram):
                    continue
            return _build_catalog_hit(item)

    if is_ww_animation_hint:
        for item, _ in _get_compiled_catalog():
            for alias in item.get("ww_creator_aliases") or ():
                al_low = str(alias).strip().lower()
                al_clean = re.sub(r"[^a-zA-Z0-9가-힣]", "", al_low)
                if al_low and (
                    re.search(rf"(?:^|[^a-z0-9]){re.escape(al_low)}(?:$|[^a-z0-9])", name_lower)
                    or (len(al_clean) >= 4 and al_clean in clean)
                ):
                    return _build_catalog_hit(item)
    return None


def smart_tokenize(
    raw_name: str,
    folder_context: str = "",
    file_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """파일명, 상위/하위 폴더 문맥, 그리고 파일 내부에서 추출한 바이너리 메타데이터를 결합하여
    제작자명(creator), 모드명(mod_title), 검색 핵심 키워드를 정밀하게 추출합니다.
    """
    file_meta = file_meta or {}

    # 1. 확장자 및 앞뒤 장식 기호(!, _ 등) 제거 + 점 구분 약어(T.O.O.L -> TOOL) 정규화
    name = collapse_dotted_acronyms(raw_name)
    name = re.sub(r"\.(package|ts4script)$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"^[!_~\-\s]+", "", name)
    name = re.sub(r"^(MOD[\s_-]+)", "", name, flags=re.IGNORECASE)

    # 2. 안전한 버전 문자열 제거 (명확한 버전 표기만 제거하여 일반 모드명 손실 방지)
    name = re.sub(r"[\s_-]+(?:v|ver|version)\s*[0-9]+(?:\.[0-9]+)*[a-z0-9]*\b", " ", name, flags=re.IGNORECASE)
    name = re.sub(r"(?<=[a-zA-Z])(?:v|ver)[0-9]+(?:\.[0-9]+)*\b", " ", name, flags=re.IGNORECASE)
    name = re.sub(r"[\s_-]+[0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z]?\b", " ", name, flags=re.IGNORECASE)
    # 괄호 안 부가 설명 제거 (예: (Required), (GLOVES), (SOCKS))
    name = re.sub(r"\([^)]*\)", " ", name)
    name = name.strip()

    creator = ""
    mod_title = name

    # 패턴 1: 대괄호 제작자명 [Creator] Title (여러 대괄호가 있을 경우 첫 번째를 제작자로 추출)
    brackets = re.findall(r"\[([^\]]+)\]", name)
    if brackets:
        creator = brackets[0].strip()
        mod_title = re.sub(r"\[[^\]]+\]", " ", name).strip()
    # 패턴 2: 'Creator - Title' 또는 'Creator x Title'
    elif " - " in name:
        parts = name.split(" - ", 1)
        creator = parts[0].strip()
        mod_title = parts[1].strip()
    elif re.search(r"\s+x\s+", name, flags=re.IGNORECASE):
        parts = re.split(r"\s+x\s+", name, maxsplit=1, flags=re.IGNORECASE)
        creator = parts[0].strip()
        mod_title = parts[1].strip()
    # 패턴 3: '..._By_Creator' 또는 '..._ByCreator'
    elif re.search(r"[\s_]by[\s_]+([a-zA-Z0-9_-]+)$", name, flags=re.IGNORECASE):
        m_by = re.search(r"([\s_]by[\s_]+([a-zA-Z0-9_-]+))$", name, flags=re.IGNORECASE)
        if m_by:
            creator = m_by.group(2).strip()
            mod_title = name[: m_by.start()].strip()
    # 패턴 3.5: 단일 하이픈 제작자 접두사 (예: 'Tmex-TOOL', 'Tmex-AllScenarios', 'Lot51-Core')
    elif "-" in name and not name.startswith("-"):
        h_prefix, h_rest = name.split("-", 1)
        if h_prefix.strip().lower() in {
            "tmex", "twistedmexi", "deaderpool", "lumpinou", "littlemssam", "lms",
            "lot51", "kuttoe", "sims4me", "bienchen", "pandasama", "wamtik", "weerbesu",
        } and h_rest.strip():
            creator = h_prefix.strip()
            mod_title = h_rest.strip()
    # 패턴 4: 언더바 구분 Creator_Mod_Name
    elif "_" in name:
        noise_parts = {"scripts", "script", "tuning", "mod", "base", "addon", "core", "required", "optional", "collection", "merge"}
        raw_parts = [p.strip() for p in name.split("_") if p.strip()]
        filtered_parts = [p for p in raw_parts if p.lower() not in noise_parts and not re.match(r"^m[0-9]{1,2}$", p.lower())]
        if len(filtered_parts) >= 2:
            creator = filtered_parts[0]
            mod_title = " ".join(filtered_parts[1:])
        elif filtered_parts:
            mod_title = " ".join(filtered_parts)

    # CamelCase 분리 적용
    mod_title = split_camel_case(mod_title)
    clean_title = re.sub(r"[^a-zA-Z0-9가-힣\s]", " ", mod_title)
    clean_title = re.sub(r"\s+", " ", clean_title).strip()

    clean_creator = re.sub(r"[^a-zA-Z0-9가-힣\s_-]", " ", creator)
    clean_creator = re.sub(r"\s+", " ", clean_creator).strip()

    # 3. 파일 내부 바이너리 메타데이터(.package / .ts4script)로 제작자명 및 모드명 보강/교정
    meta_creator = file_meta.get("inferred_creator", "").strip()
    meta_mod = file_meta.get("inferred_mod", "").strip()
    extra_creators: List[str] = []

    if meta_creator:
        if not clean_creator or clean_creator.lower() in ("ww", "mod", "sims", "sims4", "disl", "rsm", "bg", "to"):
            clean_creator = meta_creator
        elif meta_creator.lower() != clean_creator.lower():
            extra_creators.append(meta_creator)

    # 폴더 문맥에서 보조 제작자/모드 단서 추출 (예: 'MOD Cumshine', 'GSM [제작자] [모드] [버전]', 'MOD WickedWhims\Animations\Anarcis')
    _generic_folder_clues = {
        "cas", "build", "pose", "poses", "포즈", "prio", "high priority mods", "3 high priority mods",
        "4 high priority cc", "6 slider", "7 cc", "cc", "ww cc", "cc etc",
        "overrides", "override", "오버라이드", "default", "defaults", "mod", "mods", "gsm", "gm",
        "optional", "options", "addons", "add-ons", "addon", "extras", "merged", "modules",
        "추가", "선택", "선택사항", "옵션", "통합",
        "wickedwhims", "wonderfulwhims", "ww", "위키드윔즈", "위키드 윔즈", "위키드윔스", "위키드",
        "animations", "animation", "anims", "anim", "ani", "motions", "motion", "nsfw", "woohoo", "19금",
        "ww animations", "ww anim", "ww anims", "wickedwhims animations",
        "애니메이션", "애니", "ww 애니", "위키드 애니", "모션", "동작", "체위", "야스모션", "야스",
        "꾸금", "후방", "우후", "사랑나누기", "사랑 나누기",
        "성인모드", "성인 모드", "성인애니", "성인 애니", "성인모션", "성인 모션",
        "(mods 루트)",
    }

    def _clean_folder_clue(f_ctx: str) -> str:
        # 하위 폴더 경로(예: 'MOD WickedWhims\Animations\Anarcis', 'MOD\Lumpinou')에서 범용 카테고리명을 건너뛰고 실제 제작자/모드 폴더명을 추출
        parts = [p.strip() for p in re.split(r"[\\/]+", f_ctx) if p.strip()]
        candidates = list(reversed(parts)) if parts else [f_ctx]
        for target_part in candidates:
            cleaned = re.sub(
                r"^(?:[\d\-]+[\.\s_-]*)?(?:(?:MOD|GSM|GM|AA|BB|CC|DD)(?:[\s_-]*\[?\d+\]?)?[\s_-]*)+",
                "",
                target_part,
                flags=re.IGNORECASE,
            ).strip()
            cleaned = re.sub(
                r"\[\s*(?:v|ver|version)?\.?\s*[0-9]+(?:[\.\-_][0-9]+)*[a-z]?\s*\]\s*$",
                "",
                cleaned,
                flags=re.IGNORECASE,
            ).strip()
            cleaned = cleaned.strip("[]() _-")
            c_low = cleaned.lower()
            if (
                not cleaned
                or cleaned.isdigit()
                or c_low in _generic_folder_clues
                or re.match(r"^(?:ww|위키드|위키드윔즈)[\s_-]*(?:모드|폴더|애니|애니메이션|cc|addons?|extras?|anims?)$", c_low)
            ):
                continue
            return cleaned
        return ""

    if folder_context and not clean_creator:
        folder_clean = _clean_folder_clue(folder_context)
        if folder_clean:
            clean_creator = folder_clean

    if file_meta.get("manifest_name"):
        # 매니페스트 공식 명칭이 있으면 최우선 사용
        clean_title = re.sub(r"[^a-zA-Z0-9가-힣\s]", " ", file_meta["manifest_name"])
        clean_title = re.sub(r"\s+", " ", clean_title).strip()
    elif meta_mod and (
        len(clean_title) < 4
        or clean_title.lower() == clean_creator.lower()
        or (" " not in clean_title and " " in split_camel_case(meta_mod))
    ):
        meta_mod_clean = re.sub(r"\([^)]*\)", " ", meta_mod)
        clean_title = split_camel_case(meta_mod_clean)
        clean_title = re.sub(r"[^a-zA-Z0-9가-힣\s]", " ", clean_title).strip()
    elif folder_context and " " not in clean_title:
        folder_clean = _clean_folder_clue(folder_context)
        if folder_clean and re.sub(r"\s+", "", folder_clean).lower() == clean_title.lower():
            clean_title = folder_clean

    # 4. 검색 및 스니펫 채점용 핵심 키워드 구성
    stop_words = {
        "the", "sims", "sim", "mod", "mods", "scripts", "script", "tuning",
        "package", "ts4script", "standalone", "required", "optional", "core",
        "version", "ver", "addon", "add", "ons", "merge", "set",
        "female", "male", "top", "bottom", "mesh", "detailed",
    }
    keywords: List[str] = []
    combined_for_kw = f"{clean_creator} {' '.join(extra_creators)} {clean_title}"
    for w in combined_for_kw.split():
        w_lower = w.lower().strip("_-")
        if len(w_lower) >= 2 and w_lower not in stop_words and w_lower not in keywords:
            keywords.append(w_lower)

    return {
        "raw": raw_name,
        "creator": clean_creator,
        "extra_creators": extra_creators,
        "mod_title": clean_title,
        "keywords": keywords,
    }


def score_search_snippet(
    title: str,
    snippet: str,
    url: str,
    tokens: Dict[str, Any],
) -> int:
    """검색 결과 항목이 대상 모드 및 내부 추출 제작자명과 얼마나 일치하는지 점수를 계산합니다."""
    title_lower = title.lower()
    url_lower = url.lower()
    snippet_lower = snippet.lower()
    combined_text = f"{title_lower} {snippet_lower} {url_lower}"

    keywords = tokens.get("keywords", [])
    creator_lower = tokens.get("creator", "").lower().strip()
    extra_creators = [c.lower().strip() for c in tokens.get("extra_creators", []) if c]
    all_creators = [c for c in ([creator_lower] + extra_creators) if len(c) >= 3]

    # 제작자명만 일치하고 실제 모드 제목 키워드는 단 하나도 일치하지 않는 다른 모드 포스트(예: 동일 제작자의 타 모드) 탈락 처리
    creator_words_set = set(re.split(r"[^a-z0-9가-힣]+", " ".join(all_creators)))
    title_only_kws = [kw for kw in keywords if kw not in creator_words_set and len(kw) >= 3]
    if title_only_kws:
        title_kw_matches = sum(1 for kw in title_only_kws if kw in combined_text)
        if title_kw_matches == 0:
            return 0

    generic_title_words = {
        "better", "even", "more", "less", "new", "old", "custom", "default",
        "game", "in", "on", "of", "for", "and", "with", "no", "not", "all",
        "cas", "ui", "bg", "base", "pack", "set", "v1", "v2", "v3", "v4", "v5",
        "bright", "dark", "soft", "gentle", "extended", "overhaul", "control",
        "controls", "interactions", "interaction", "sims", "sim", "mod", "mods",
        "life", "stages", "family", "babies", "phone", "calls", "adult", "mood",
    }
    specific_title_kws = [kw for kw in title_only_kws if kw not in generic_title_words and len(kw) >= 3]

    match_count = sum(1 for kw in keywords if kw in combined_text)
    if match_count == 0:
        return 0

    score = match_count * 15

    # 제작자명이 일치하면 큰 가산점, 반대로 제작자명이 명확한데 URL/제목/스니펫 어디에도 없으면 즉시 탈락(무관한 링크 차단)
    creator_matched = False
    for c in all_creators:
        c_slug = re.sub(r"[^a-z0-9]", "", c)
        if c in combined_text or (len(c_slug) >= 4 and c_slug in re.sub(r"[^a-z0-9]", "", combined_text)):
            creator_matched = True
            if c in url_lower or c_slug in re.sub(r"[^a-z0-9]", "", url_lower):
                score += 65
            if c in title_lower:
                score += 45
            else:
                score += 25
            break

    if all_creators and not creator_matched:
        # 제작자가 식별되었는데 검색 결과에 제작자명이 전혀 없으면 관련 없는 타인의 모드로 간주하여 즉시 탈락
        return 0

    # 제작자가 식별되지 않은 미상 모드의 경우, 고유한 제목 키워드가 제목/URL에 최소 2개 이상(또는 8글자 이상 고유 단어) 직접 포함되어야만 인정
    title_or_url_text = f"{title_lower} {url_lower}"
    if not all_creators:
        spec_matches_in_head = [kw for kw in specific_title_kws if kw in title_or_url_text]
        if len(spec_matches_in_head) < 2 and not any(len(kw) >= 9 for kw in spec_matches_in_head):
            return 0
    elif title_only_kws:
        if not any(kw in title_or_url_text for kw in title_only_kws):
            return 0

    # 제목 및 URL 슬러그에 모드 제목 키워드 포함 시 가산점
    for kw in keywords:
        if kw in title_lower:
            score += 25
        if kw in url_lower:
            score += 35

    # 타 언어 번역본(/translations/) 링크는 원본 모드가 아닐 확률이 높으므로 감점
    raw_lower = tokens.get("raw", "").lower()
    if "/translations/" in url_lower and "translation" not in raw_lower and "한글" not in raw_lower:
        score -= 50

    # 배포처 도메인 신뢰도 가산점 (제작자 공식 Patreon 포스트가 있을 경우 우선순위 부여)
    for dom, _ in RELIABLE_DOMAINS:
        if dom in url_lower:
            score += 20
            if dom == "patreon.com" and "/posts/" in url_lower:
                score += 25
            break

    return score


def _explain_snippet_rejection(
    title: str, snippet: str, url: str, tokens: Dict[str, Any], score: int
) -> str:
    """검색 후보 링크가 임계값(85점)을 통과하지 못한 구체적 사유를 반환합니다."""
    title_lower = title.lower()
    snippet_lower = snippet.lower()
    url_lower = url.lower()
    combined_text = f"{title_lower} {snippet_lower} {url_lower}"
    title_or_url_text = f"{title_lower} {url_lower}"

    keywords = tokens.get("keywords", [])
    creator_lower = tokens.get("creator", "").lower().strip()
    extra_creators = [c.lower().strip() for c in tokens.get("extra_creators", []) if c]
    all_creators = [c for c in ([creator_lower] + extra_creators) if len(c) >= 3]

    if not keywords:
        return "파일명 및 내부 메타데이터에서 추출된 유효 검색 키워드 없음"

    creator_words_set = set(re.split(r"[^a-z0-9가-힣]+", " ".join(all_creators)))
    title_only_kws = [kw for kw in keywords if kw not in creator_words_set and len(kw) >= 3]
    if title_only_kws and sum(1 for kw in title_only_kws if kw in combined_text) == 0:
        return f"모드 제목 핵심 키워드({', '.join(title_only_kws[:4])})가 검색 결과에 전혀 없음"

    if sum(1 for kw in keywords if kw in combined_text) == 0:
        return f"검색 키워드({', '.join(keywords[:4])}) 불일치"

    creator_matched = False
    for c in all_creators:
        c_slug = re.sub(r"[^a-z0-9]", "", c)
        if c in combined_text or (len(c_slug) >= 4 and c_slug in re.sub(r"[^a-z0-9]", "", combined_text)):
            creator_matched = True
            break
    if all_creators and not creator_matched:
        return f"추출된 제작자명({', '.join(all_creators)})이 검색 결과 제목/URL/본문에 없어 타인 모드로 기각됨"

    if not all_creators:
        return "제작자 미상 상태에서 제목/URL 내 고유 모드명 키워드 일치 수 부족(오탐 방지 필터 기각)"
    if title_only_kws and not any(kw in title_or_url_text for kw in title_only_kws):
        return f"제작자명은 일치하나 제목/URL에 모드 고유 단어({', '.join(title_only_kws[:3])})가 없음"

    return f"유사도 점수 미달 ({score}점 < 안전 기준 85점)"


_HTTP_PAGE_CACHE_LOCK = threading.Lock()
_HTTP_PAGE_CACHE: Dict[Tuple[str, str], Tuple[float, "_CachedHttpResponse"]] = {}
_HTTP_PAGE_INFLIGHT_LOCKS: Dict[Tuple[str, str], threading.Lock] = {}
_HTTP_PAGE_CACHE_TTL = 45.0
_HTTP_PAGE_CACHE_MAX_BYTES = 3 * 1024 * 1024
_HTTP_PAGE_CACHE_MAX_ENTRIES = 128


class _CachedHttpResponse:
    """읽기 전용 HTTP GET 응답을 스레드 안전하게 재사용하기 위한 경량 응답 래퍼."""

    def __init__(self, resp: Any) -> None:
        self.status_code: int = int(resp.status_code)
        self.url: str = str(getattr(resp, "url", "") or "")
        self.headers = CaseInsensitiveDict(getattr(resp, "headers", {}) or {})
        self.encoding: Optional[str] = getattr(resp, "encoding", None)
        self.content: bytes = bytes(getattr(resp, "content", b"") or b"")
        self.text: str = str(getattr(resp, "text", "") or "")

    def json(self) -> Any:
        if self.text:
            return json.loads(self.text)
        return json.loads(self.content.decode(self.encoding or "utf-8", errors="replace"))

    def raise_for_status(self) -> None:
        if 400 <= self.status_code < 600:
            raise RuntimeError(f"HTTP {self.status_code} Error for url: {self.url}")

    def close(self) -> None:
        pass


def _cached_safe_https_get(
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    timeout: Any = 10,
) -> Any:
    """비스트리밍 읽기 전용 GET 요청을 URL 기준 단기(45초 TTL) Singleflight 메모리 캐시로 병합합니다.
    (동시 다발 스캔 시 동일 Patreon/MTS/Deaderpool/검색 페이지 중복 조회 방지; HTTP 200 & 3MB 이하만 캐싱)
    """
    accept_hdr = str((headers or {}).get("Accept", ""))
    cache_key = (url, accept_hdr)
    now = time.monotonic()

    with _HTTP_PAGE_CACHE_LOCK:
        cached_entry = _HTTP_PAGE_CACHE.get(cache_key)
        if cached_entry is not None:
            expires_at, cached_resp = cached_entry
            if now < expires_at:
                return cached_resp
            _HTTP_PAGE_CACHE.pop(cache_key, None)
        inflight_lock = _HTTP_PAGE_INFLIGHT_LOCKS.get(cache_key)
        if inflight_lock is None:
            inflight_lock = threading.Lock()
            _HTTP_PAGE_INFLIGHT_LOCKS[cache_key] = inflight_lock

    with inflight_lock:
        now = time.monotonic()
        with _HTTP_PAGE_CACHE_LOCK:
            cached_entry = _HTTP_PAGE_CACHE.get(cache_key)
            if cached_entry is not None:
                expires_at, cached_resp = cached_entry
                if now < expires_at:
                    return cached_resp
                _HTTP_PAGE_CACHE.pop(cache_key, None)

        resp = safe_https_get(url, headers=headers, timeout=timeout)
        if getattr(resp, "status_code", 0) == 200 and len(getattr(resp, "content", b"") or b"") <= _HTTP_PAGE_CACHE_MAX_BYTES:
            wrapped = _CachedHttpResponse(resp)
            with _HTTP_PAGE_CACHE_LOCK:
                if len(_HTTP_PAGE_CACHE) >= _HTTP_PAGE_CACHE_MAX_ENTRIES:
                    _HTTP_PAGE_CACHE.clear()
                _HTTP_PAGE_CACHE[cache_key] = (time.monotonic() + _HTTP_PAGE_CACHE_TTL, wrapped)
            return wrapped
        return resp


def search_and_rank_distribution_links(tokens: Dict[str, Any], timeout: int = 8) -> List[Tuple[str, str, str]]:
    """추출된 제작자명과 모드명을 바탕으로 검색을 수행하고,
    동일 URL을 가리키는 다중 앵커(<a>) 텍스트를 병합하여 정확한 제목과 스니펫으로 유사도를 채점합니다.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    has_korean = bool(re.search(r"[가-힣]", tokens["raw"] + " " + tokens["mod_title"]))
    prefix = "심즈4" if has_korean else "Sims 4"

    query_variants = []
    base_parts = [prefix]
    if tokens["creator"]:
        base_parts.append(tokens["creator"])
    for ec in tokens.get("extra_creators", [])[:1]:
        if ec.lower() != tokens["creator"].lower():
            base_parts.append(ec)

    title_words = tokens["mod_title"].split() if tokens["mod_title"] and tokens["mod_title"].lower() != tokens["creator"].lower() else []
    if title_words:
        query_variants.append(" ".join(base_parts + [" ".join(title_words[:5])]))
        # 하위 모듈/팩 부제가 붙어 있어 검색 결과가 안 나오는 경우를 대비해 핵심 앞 2단어 쿼리도 준비
        if len(title_words) > 2:
            query_variants.append(" ".join(base_parts + [" ".join(title_words[:2])]))
    else:
        query_variants.append(" ".join(base_parts))

    candidates: List[Tuple[int, str, str, str]] = []
    rejected_candidates: List[Tuple[int, str, str, str, str]] = []
    raw_candidate_count = 0
    seen_norm_urls = set()

    for query in query_variants:
        url_groups: Dict[str, Dict[str, Any]] = {}
        search_url = f"https://search.naver.com/search.naver?query={urllib.parse.quote(query)}"
        try:
            r = _cached_safe_https_get(search_url, headers=headers, timeout=timeout)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    if not is_valid_https_url(href):
                        continue

                    norm_href = normalize_distribution_url(href)
                    if not is_valid_https_url(norm_href):
                        continue
                    if norm_href.lower() in IGNORED_ROOT_URLS or norm_href in seen_norm_urls:
                        continue

                    matched_dom_label = None
                    for dom, label in RELIABLE_DOMAINS:
                        if dom in norm_href.lower():
                            matched_dom_label = label
                            break

                    if not matched_dom_label:
                        continue

                    text = a.get_text(" ", strip=True).replace("새 창 열림", "").strip()
                    if norm_href not in url_groups:
                        url_groups[norm_href] = {
                            "label": matched_dom_label,
                            "url": norm_href,
                            "texts": [],
                        }
                    if text and text not in url_groups[norm_href]["texts"]:
                        url_groups[norm_href]["texts"].append(text)
        except NetworkSecurityError:
            raise
        except Exception:
            pass

        # 디시인사이드 심즈 갤러리(id=sims, thesims, sims4 등) 게시글 검색 연동
        try:
            dc_q = urllib.parse.quote(query)
            r_dc = _cached_safe_https_get(f"https://search.dcinside.com/post/q/{dc_q}", headers=headers, timeout=timeout)
            if r_dc.status_code == 200:
                soup_dc = BeautifulSoup(r_dc.text, "html.parser")
                for li in soup_dc.select("ul.sch_result_list > li"):
                    a_tit = li.select_one("a.tit_txt[href]")
                    if not a_tit:
                        continue
                    dc_href = a_tit["href"].strip()
                    if not is_valid_https_url(dc_href):
                        continue
                    if "gall.dcinside.com" not in dc_href or "board/view" not in dc_href:
                        continue
                    # 심즈 관련 갤러리(id=sims, thesims, sims4 등) 게시글만 선별
                    if not any(g in dc_href.lower() for g in ("id=sims", "id=thesims", "id=sims4", "id=game_sims")):
                        continue
                    norm_dc = normalize_distribution_url(dc_href)
                    if not is_valid_https_url(norm_dc) or norm_dc in seen_norm_urls:
                        continue
                    tit_text = a_tit.get_text(" ", strip=True)
                    dsc_el = li.select_one("p.link_dsc_txt")
                    dsc_text = dsc_el.get_text(" ", strip=True) if dsc_el else ""
                    if norm_dc not in url_groups:
                        url_groups[norm_dc] = {
                            "label": "디시인사이드",
                            "url": norm_dc,
                            "texts": [],
                        }
                    if tit_text:
                        url_groups[norm_dc]["texts"].append(tit_text)
                    if dsc_text:
                        url_groups[norm_dc]["texts"].append(dsc_text)
        except NetworkSecurityError:
            raise
        except Exception:
            pass

        # ModTheSims (MTS) 자체 검색(browse.php) 폴백 연동 (네이버/디시에 색인되지 않은 영문 모드 대응)
        if not has_korean:
            try:
                base_prefix_str = " ".join(base_parts).strip()
                query_tail = query[len(base_prefix_str):].strip() if query.startswith(base_prefix_str) else ""
                mts_tag_candidates: List[str] = []
                if query_tail:
                    mts_tag_candidates.append(query_tail)
                if len(title_words) >= 2:
                    two_w = " ".join(title_words[:2]).strip()
                    if two_w and two_w not in mts_tag_candidates:
                        mts_tag_candidates.append(two_w)
                if not mts_tag_candidates and tokens.get("creator"):
                    mts_tag_candidates.append(tokens["creator"])

                for mts_tag in mts_tag_candidates:
                    mts_search_url = (
                        f"https://modthesims.info/browse.php?gs=4&f=38&showType=1&tag={urllib.parse.quote(mts_tag)}"
                    )
                    r_mts = _cached_safe_https_get(mts_search_url, headers=headers, timeout=timeout)
                    if r_mts.status_code == 200:
                        soup_mts = BeautifulSoup(r_mts.text, "html.parser")
                        cards = soup_mts.select("li.smol-card-component")
                        for card in cards:
                            a_dl = card.select_one("p.downloadtitle a[href]") or card.select_one("a[href*='/d/']")
                            if not a_dl:
                                continue
                            raw_mts_href = urllib.parse.urljoin("https://modthesims.info", a_dl["href"].strip())
                            if not is_valid_https_url(raw_mts_href) or "/d/" not in raw_mts_href.lower():
                                continue
                            norm_mts = normalize_distribution_url(raw_mts_href)
                            if not is_valid_https_url(norm_mts) or norm_mts in seen_norm_urls:
                                continue
                            tit_text = a_dl.get_text(" ", strip=True)
                            creator_el = card.select_one("span.downloadcreatorname")
                            creator_text = creator_el.get_text(" ", strip=True) if creator_el else ""
                            prev_el = card.select_one("p.downloadPreview")
                            prev_text = prev_el.get_text(" ", strip=True) if prev_el else ""
                            if norm_mts not in url_groups:
                                url_groups[norm_mts] = {
                                    "label": "ModTheSims",
                                    "url": norm_mts,
                                    "texts": [],
                                }
                            if tit_text and tit_text not in url_groups[norm_mts]["texts"]:
                                url_groups[norm_mts]["texts"].append(tit_text)
                            if creator_text:
                                c_tag = f"by {creator_text}"
                                if c_tag not in url_groups[norm_mts]["texts"]:
                                    url_groups[norm_mts]["texts"].append(c_tag)
                            if prev_text and prev_text not in url_groups[norm_mts]["texts"]:
                                url_groups[norm_mts]["texts"].append(prev_text)
                        if cards:
                            break
            except NetworkSecurityError:
                raise
            except Exception:
                pass

        for norm_href, group in url_groups.items():
            raw_candidate_count += 1
            texts = group["texts"]
            title_candidates = [
                t for t in texts
                if len(t) >= 4
                and "›" not in t
                and not re.match(r"^(?:www\.|https?://|[0-9]{4}\.[0-9]{2}|[0-9]+주 전|[0-9]+일 전)", t.lower())
                and t.lower() not in ("patreon", "curseforge", "tumblr", "mod the sims", "itch.io")
            ]
            best_title = title_candidates[0] if title_candidates else (texts[0] if texts else f"{group['label']} 배포 페이지")
            full_snippet = " ".join(texts)

            score = score_search_snippet(best_title, full_snippet, norm_href, tokens)
            if score >= 85:
                seen_norm_urls.add(norm_href)
                candidates.append((score, group["label"], best_title[:65], norm_href))
            else:
                rej_reason = _explain_snippet_rejection(best_title, full_snippet, norm_href, tokens, score)
                rejected_candidates.append((score, group["label"], best_title[:65], norm_href, rej_reason))

        if candidates:
            break

    candidates.sort(key=lambda x: x[0], reverse=True)
    rejected_candidates.sort(key=lambda x: x[0], reverse=True)

    if candidates:
        fail_reason = ""
    elif not tokens.get("keywords"):
        fail_reason = "파일명 및 내부 메타데이터에서 유효한 검색 키워드가 추출되지 않음"
    elif raw_candidate_count == 0:
        fail_reason = (
            f"웹 검색(시도 쿼리: {', '.join(repr(q) for q in query_variants)}) 결과에서 "
            "신뢰 도메인(Patreon, CurseForge, MTS, Tumblr, 네이버 블로그, 포스타입, 디시 심즈갤 등) 후보 링크가 0건 수집됨"
        )
    else:
        top_rej = rejected_candidates[0]
        fail_reason = (
            f"웹 검색(시도 쿼리: {', '.join(repr(q) for q in query_variants)})에서 후보 링크 {raw_candidate_count}건이 수집되었으나 "
            f"모두 오탐 방지 기준(85점) 미달로 기각됨 (최고 점수 후보: [{top_rej[1]}] '{top_rej[2]}' ({top_rej[3]}) -> {top_rej[0]}점, 사유: {top_rej[4]})"
        )

    tokens["_search_diag"] = {
        "queries_tried": query_variants,
        "raw_candidate_count": raw_candidate_count,
        "rejected_samples": rejected_candidates[:3],
        "failure_reason": fail_reason,
    }

    return [(dom_label, title, href) for _, dom_label, title, href in candidates]


def _is_library_catalog_mismatch(matched_catalog: str, actual_file_name: str) -> bool:
    """라이브러리/코어 유틸리티/상위 본체 카탈로그가 하위 폴더 내 무관한 모드·애니메이션에 의해 오매칭되었는지 판별합니다."""
    fn_low = Path(str(actual_file_name or "").replace("\\", "/")).name.strip().lower()
    if not matched_catalog or not fn_low:
        return False
    if matched_catalog == "XML Injector":
        return not ("xml" in fn_low and "injector" in fn_low)
    if matched_catalog == "Lot 51 Core Library":
        return "lot51" not in fn_low and "lot 51" not in fn_low
    if matched_catalog == "Lumpinou's Toolbox":
        return "toolbox" not in fn_low
    if matched_catalog == "WickedWhims":
        return not (
            "turbodriver_wickedwhims" in fn_low
            or fn_low in ("wickedwhims.ts4script", "wickedwhims.package")
            or fn_low.startswith(("wickedwhims_scripts", "wickedwhims_tuning"))
        )
    if matched_catalog == "WonderfulWhims":
        return not (
            "turbodriver_wonderfulwhims" in fn_low
            or fn_low in ("wonderfulwhims.ts4script", "wonderfulwhims.package")
            or fn_low.startswith(("wonderfulwhims_scripts", "wonderfulwhims_tuning"))
        )
    if matched_catalog == "MC Command Center (MCCC)":
        return not (fn_low.startswith("mc_") or "mccc" in fn_low or "cmd_center" in fn_low)
    if matched_catalog == "T.O.O.L":
        fn_norm = collapse_dotted_acronyms(fn_low).lower()
        return not (
            ("tmex" in fn_low and "tool" in fn_norm)
            or "t.o.o.l" in fn_low
            or fn_low.startswith("tool")
            or "부밖사이" in fn_low
            or "takes objects off lot" in fn_low
        )
    if matched_catalog == "All Scenarios":
        fn_compact = re.sub(r"[^a-z0-9]", "", fn_low)
        return not ("allscenarios" in fn_compact or ("all" in fn_low and "scenario" in fn_low))
    if matched_catalog == "파이 메뉴 정렬 모드":
        return not (
            "파이 메뉴" in fn_low
            or "파이메뉴" in fn_low
            or "wamtik" in fn_low
            or "222905723480" in fn_low
            or bool(re.match(r"^[!_~\s]*(?:\[[^\]]+\]\s*)?sorter(?:$|[\s_.\-]|v\d)", fn_low))
        )
    return False


def find_direct_mod_page(
    mod_or_file_name: str,
    file_path: Optional[str] = None,
    folder_name: Optional[str] = None,
    rpo_channel: Optional[str] = None,
    ww_channel: Optional[str] = None,
    pep_channel: Optional[str] = None,
) -> Dict[str, Any]:
    """모드 파일(.package / .ts4script) 내부의 메타데이터 및 파일명을 분석하여 실제 공식 배포 페이지를 반환합니다.
    1순위: 파일 내부 바이너리/매니페스트(LlamaLogic ModFileManifest, .pyc, XML Tuning)에 내장된 공식 URL (100% 정확)
    2순위: 핵심 코어 모드 카탈로그 매칭 (MCCC, WickedWhims 본체, 바람별 한글화 등)
    3순위: 파일 내부에서 추출한 제작자명/모드명/튜닝 식별자 기반 스마트 웹 검색 및 유사도 랭킹
    4순위: 확실한 배포 링크를 찾을 수 없는 경우 무관한 링크 대신 빈 링크('링크를 찾을 수 없습니다.') 반환
    """
    # 1. 파일 내부 바이너리/아카이브 메타데이터 추출 (방법 1)
    file_meta = extract_mod_file_metadata(file_path)
    is_ww_anim = bool(file_meta.get("is_ww_animation"))

    # 2. 핵심 코어 모드 카탈로그 확인 (파일명 우선, 매칭 없을 시 내부 식별명 및 폴더명 보조 확인)
    actual_fn = Path(file_path).name if file_path else mod_or_file_name

    def _validated_catalog(cand_res: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if cand_res and _is_library_catalog_mismatch(cand_res.get("matched_catalog", ""), actual_fn):
            return None
        return cand_res

    catalog_res = _validated_catalog(
        check_known_catalog(
            mod_or_file_name,
            rpo_channel=rpo_channel,
            ww_channel=ww_channel,
            pep_channel=pep_channel,
            is_ww_animation_hint=is_ww_anim,
        )
    )
    if not catalog_res and file_meta.get("manifest_name"):
        catalog_res = _validated_catalog(
            check_known_catalog(
                file_meta["manifest_name"],
                rpo_channel=rpo_channel,
                ww_channel=ww_channel,
                pep_channel=pep_channel,
                is_ww_animation_hint=is_ww_anim,
            )
        )
    if not catalog_res and file_meta.get("inferred_mod"):
        creator_hint = file_meta.get("inferred_creator") or ""
        catalog_res = _validated_catalog(
            check_known_catalog(
                f"{creator_hint} {file_meta['inferred_mod']}".strip(),
                rpo_channel=rpo_channel,
                ww_channel=ww_channel,
                pep_channel=pep_channel,
                is_ww_animation_hint=is_ww_anim,
            )
        )
    if not catalog_res and is_ww_anim and file_meta.get("inferred_creator"):
        catalog_res = _validated_catalog(
            check_known_catalog(
                file_meta["inferred_creator"],
                rpo_channel=rpo_channel,
                ww_channel=ww_channel,
                pep_channel=pep_channel,
                is_ww_animation_hint=True,
            )
        )
    if not catalog_res and folder_name:
        catalog_res = _validated_catalog(
            check_known_catalog(
                folder_name,
                rpo_channel=rpo_channel,
                ww_channel=ww_channel,
                pep_channel=pep_channel,
                is_ww_animation_hint=is_ww_anim,
            )
        )
    if catalog_res:
        if catalog_res.get("version") and not file_meta.get("version"):
            file_meta["version"] = catalog_res["version"]
        if catalog_res.get("is_ww_animation") and file_meta.get("urls"):
            display_mod_name = (
                file_meta.get("manifest_name")
                or (file_meta["display_names"][0] if file_meta.get("display_names") else "")
                or catalog_res.get("mod_title")
                or mod_or_file_name
            )
            creator_str = catalog_res.get("creator") or file_meta.get("inferred_creator") or ""
            title_prefix = f"[{creator_str}] {display_mod_name}".strip() if creator_str else display_mod_name
            cat_urls_only = [lk[2] for lk in (catalog_res.get("candidate_links") or [])]
            embedded_only = [u for u in file_meta["urls"] if u not in cat_urls_only]
            if embedded_only:
                merged_links: List[Tuple[str, str, str]] = [
                    (f"{label_for_url(u)} (파일 내장 공식 링크)", title_prefix, u)
                    for u in embedded_only
                ]
                for lk in catalog_res.get("candidate_links") or []:
                    if lk[2] not in embedded_only:
                        merged_links.append(lk)
                catalog_res["candidate_links"] = merged_links
                catalog_res["primary_url"] = merged_links[0][2]
                catalog_res["source_name"] = merged_links[0][0]
        catalog_res["extracted_meta"] = file_meta
        catalog_res["is_verified_source"] = True
        catalog_res["diagnostics"] = {
            "match_stage": "known_catalog",
            "matched_catalog": catalog_res.get("matched_catalog", ""),
            "failure_reason": "",
        }
        return catalog_res

    # 3. 파일 내부에 제작자가 직접 심어둔 공식 배포 URL이 존재하는 경우 반환
    if file_meta.get("urls"):
        embedded_links: List[Tuple[str, str, str]] = []
        display_mod_name = (
            file_meta.get("manifest_name")
            or file_meta.get("inferred_mod")
            or mod_or_file_name
        )
        creator_str = file_meta.get("inferred_creator") or ""
        title_prefix = f"[{creator_str}] {display_mod_name}".strip() if creator_str else display_mod_name

        for u in file_meta["urls"]:
            lbl = f"{label_for_url(u)} (파일 내장 공식 링크)"
            embedded_links.append((lbl, title_prefix, u))

        return {
            "found": True,
            "is_verified_source": True,
            "primary_url": embedded_links[0][2],
            "source_name": embedded_links[0][0],
            "candidate_links": embedded_links,
            "extracted_meta": file_meta,
            "query": title_prefix,
            "diagnostics": {
                "match_stage": "embedded_url",
                "failure_reason": "",
            },
        }

    # 4. 파일 내부 메타데이터 + 폴더 문맥 + 파일명 스마트 토큰화
    tokens = smart_tokenize(mod_or_file_name, folder_context=folder_name or "", file_meta=file_meta)

    # 5. 웹 검색 및 스니펫 유사도 랭킹 (엄격한 제작자+모드명 일치 기준 통과 시에만 채택)
    ranked_links = search_and_rank_distribution_links(tokens)
    search_diag = tokens.get("_search_diag", {})
    diag_info = {
        "match_stage": "web_search" if ranked_links else "not_found",
        "tokenized_creator": tokens.get("creator", ""),
        "tokenized_mod_title": tokens.get("mod_title", ""),
        "tokenized_keywords": tokens.get("keywords", []),
        "queries_tried": search_diag.get("queries_tried", []),
        "raw_candidate_count": search_diag.get("raw_candidate_count", 0),
        "rejected_samples": search_diag.get("rejected_samples", []),
        "failure_reason": search_diag.get("failure_reason", ""),
    }

    if ranked_links:
        primary_label, _, primary_url = ranked_links[0]
        return {
            "found": True,
            "is_verified_source": False,
            "primary_url": primary_url,
            "source_name": primary_label,
            "candidate_links": ranked_links[:5],
            "extracted_meta": file_meta,
            "query": f"{tokens['creator']} {tokens['mod_title']}".strip(),
            "diagnostics": diag_info,
        }

    # 6. 확실한 배포처 링크를 찾을 수 없는 경우 관련 없는 검색 링크를 반환하지 않고 빈 값 반환
    return {
        "found": False,
        "is_verified_source": False,
        "primary_url": "",
        "source_name": "링크를 찾을 수 없습니다.",
        "candidate_links": [],
        "extracted_meta": file_meta,
        "query": "",
        "diagnostics": diag_info,
    }


_CREATOR_PREFIX_TOKENS = frozenset({
    "tmex", "twistedmexi", "twisted", "mexi", "deaderpool", "turbodriver",
    "weerbesu", "lumpinou", "littlemssam", "lms", "pandasama", "scumbumbo",
    "sacrificial", "simkatu", "kuttoe", "zerbu", "adeepindigo", "sims4me",
    "bienchen", "lot51", "frankk", "chingyu", "mizoreyukii", "ravasheen",
    "roburky", "wamtik", "kawaiistacie", "바람별",
})


def _match_score_mod_name(target: str, candidate: str) -> int:
    """대상 모드/파일명과 원격 포스트 제목·첨부파일명 간의 일치 점수를 계산합니다."""
    noise = {"package", "ts4script", "zip", "rar", "7z", "mod", "mods", "sims", "sims4", "the", "v1", "v2", "by"}
    target_norm = collapse_dotted_acronyms(target)
    candidate_norm = collapse_dotted_acronyms(candidate)
    t_no_ver = re.sub(r"(?:^|[\s_\-\[\(])(?:v|ver|version|a|b)?[0-9]+(?:\.[0-9]+)*[a-z]?(?=$|[^a-zA-Z0-9.])", " ", target_norm, flags=re.IGNORECASE)
    c_no_ver = re.sub(r"(?:^|[\s_\-\[\(])(?:v|ver|version|a|b)?[0-9]+(?:\.[0-9]+)*[a-z]?(?=$|[^a-zA-Z0-9.])", " ", candidate_norm, flags=re.IGNORECASE)
    t_words = [
        w for w in re.split(r"[^a-zA-Z0-9가-힣]+", split_camel_case(t_no_ver).lower())
        if len(w) >= 2 and not w.isdigit() and w not in noise
    ]
    c_clean = split_camel_case(c_no_ver).lower()
    c_words = [
        w for w in re.split(r"[^a-zA-Z0-9가-힣]+", c_clean)
        if len(w) >= 2 and not w.isdigit() and w not in noise
    ]
    c_words_set = set(c_words)
    t_words_set = set(t_words)
    score = 0
    distinctive_hits = 0
    t_distinctive = [w for w in t_words if w not in _CREATOR_PREFIX_TOKENS]
    for w in t_words:
        is_creator_tok = w in _CREATOR_PREFIX_TOKENS
        if w in c_words_set:
            score += 10 if is_creator_tok else 30
            if not is_creator_tok:
                distinctive_hits += 1
        elif len(w) >= 3 and w in c_clean:
            score += 5 if is_creator_tok else 15
            if not is_creator_tok:
                distinctive_hits += 1
    # 후보 파일명에 대상 파일명에는 없는 부가 옵션 단어(예: CatsDogs, Toddlers 등)가 붙어 있으면 감점하여 본체 파일 우선 선택
    extra_c_words = [cw for cw in c_words_set if cw not in t_words_set and len(cw) >= 2]
    score -= len(extra_c_words) * 5
    t_low = target_norm.lower()
    cand_low = candidate_norm.lower()
    special_matched = False
    if " mod" in t_low and " mod" in cand_low:
        score += 10
    if ("trailer" in cand_low or "lot&sims" in cand_low) and "trailer" not in t_low and "lot" not in t_low:
        score -= 40
    if "_test" in cand_low and "test" not in t_low:
        score -= 60
    if "gift" in t_low and "gift" in cand_low:
        score += 25
    if "affection" in t_low and "affection" in cand_low:
        score += 25
    if "handbag" in t_low.replace(" ", "") and "handbag" in cand_low.replace(" ", ""):
        score += 40
        special_matched = True
    if "cas tuning add-on" in t_low and "hands close up" not in t_low and "stand still constructor" in cand_low:
        score += 150
        special_matched = True
    t_compact = re.sub(r"[^a-zA-Z0-9가-힣]+", "", split_camel_case(t_no_ver).lower())
    cand_compact = re.sub(r"[^a-zA-Z0-9가-힣]+", "", c_clean)
    if "facialoverlay" in t_compact:
        if "facialoverlay" in cand_compact:
            score += 80
            special_matched = True
        elif any(other in cand_compact for other in ("werewolf", "motive", "asymcelebsocial", "uimood", "standingidle")):
            score -= 50
    if "talents" in t_compact and "weaknesses" in t_compact and "talents" in cand_compact and "weaknesses" in cand_compact:
        score += 60
        special_matched = True
    # 제작자 접두어('tmex', 'lumpinou' 등)만 일치하고 실제 모드 식별 단어가 전혀 겹치지 않으면 0점 이하로 차단
    if t_distinctive and distinctive_hits == 0 and not special_matched:
        return min(0, score - 20)
    return score


def _inspect_curseforge_mod_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """CurseForge 심즈 4 모드 페이지에서 cfwidget API 및 ForgeCDN(HTTPS 전용)을 통해 직접 다운로드 URL을 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="CurseForge 카탈로그 조회")

    # URL에 /files/<file_id>가 포함되어 있으면 파일 ID 보존
    m_url_fid = re.search(r"/files/(\d+)", url)
    parsed = urllib.parse.urlparse(normalize_distribution_url(url))
    path = parsed.path.strip("/")
    if not path.startswith("sims4/mods/"):
        return None

    api_url = f"https://api.cfwidget.com/{path}"
    validate_https_url(api_url, allow_fragment=False, purpose="cfwidget 원격 카탈로그 API 조회")
    try:
        r = _cached_safe_https_get(api_url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
        if r.status_code == 202:
            time.sleep(1.5)
            r = _cached_safe_https_get(api_url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
        if r.status_code == 200:
            data = r.json()
            title = data.get("title") or ""
            dl_main = data.get("download") or {}
            files_list = data.get("files") or []

            candidates: List[Tuple[int, str, int, str, str]] = []
            if dl_main.get("id") and dl_main.get("name"):
                fn = dl_main["name"]
                disp = dl_main.get("display") or ""
                score = _match_score_mod_name(target_mod_name, fn) + 25
                candidates.append((score, fn, int(dl_main["id"]), dl_main.get("uploaded_at", ""), disp))

            for f_obj in files_list:
                fid = f_obj.get("id")
                fn = f_obj.get("name") or f_obj.get("display") or ""
                disp = f_obj.get("display") or ""
                if fid and fn:
                    score = _match_score_mod_name(target_mod_name, fn)
                    candidates.append((score, fn, int(fid), f_obj.get("uploaded_at", ""), disp))

            if candidates:
                candidates.sort(key=lambda x: (x[0], x[3]), reverse=True)
                best_score, best_fn, best_fid, best_uploaded_at, best_disp = candidates[0]
                t_cat = check_known_catalog(target_mod_name) if target_mod_name else None
                b_cat = check_known_catalog(best_fn)
                if t_cat and b_cat and t_cat.get("matched_catalog") != b_cat.get("matched_catalog"):
                    return None
                if t_cat and _is_library_catalog_mismatch(t_cat.get("matched_catalog", ""), best_fn):
                    return None
                if not t_cat and target_mod_name and best_score < 0:
                    return None
                s_id = str(best_fid)
                if len(s_id) <= 4:
                    part1, part2 = s_id, "0"
                else:
                    part1 = s_id[:4]
                    part2 = s_id[4:].lstrip("0") or "0"

                cdn_url = f"https://edge.forgecdn.net/files/{part1}/{part2}/{urllib.parse.quote(best_fn)}"
                validate_https_url(cdn_url, allow_fragment=False, purpose="ForgeCDN 다운로드 URL 검증")
                fn_ver = (
                    extract_version_from_filename(best_fn)
                    or extract_version_from_filename(best_disp)
                    or extract_version_from_filename(title)
                )
                ver_str = fn_ver.lstrip("vV") if fn_ver else ""
                if not ver_str and best_uploaded_at:
                    cat_cf = check_known_catalog(target_mod_name) or check_known_catalog(best_fn) or {}
                    cat_cf_ver = str(cat_cf.get("version") or "").strip().lstrip("vV")
                    has_explicit_non_date_ver = bool(
                        cat_cf_ver and not re.match(r"^20\d{2}\.\d{2}\.\d{2}$", cat_cf_ver)
                    )
                    if not has_explicit_non_date_ver:
                        try:
                            iso_s = str(best_uploaded_at).strip().replace("Z", "+00:00")
                            dt_cf = datetime.datetime.fromisoformat(iso_s)
                            utc_str = dt_cf.astimezone(datetime.timezone.utc).strftime("%Y.%m.%d")
                            kst_str = dt_cf.astimezone(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y.%m.%d")
                            ver_str = cat_cf_ver if cat_cf_ver in (utc_str, kst_str) else kst_str
                        except Exception:
                            pass

                return {
                    "status": "free_direct",
                    "title": title or best_fn,
                    "version": ver_str,
                    "file_name": best_fn,
                    "download_url": cdn_url,
                    "page_url": url,
                }
    except NetworkSecurityError:
        raise
    except Exception:
        pass

    # cfwidget API에 아직 인덱싱되지 않아 404를 반환하는 CurseForge 모드의 경우,
    # URL의 /files/<id> 또는 슬러그별 ForgeCDN 파일 ID 매핑으로 직접 ForgeCDN 다운로드 링크를 검증·추출
    cf_fallback_map: Dict[str, Tuple[str, str]] = {
        "sims4/mods/remove-sims-from-conversation": ("9084614", "Kallixer_RemoveSimsFromConversation_v2a.zip"),
    }
    fallback_fid = m_url_fid.group(1) if m_url_fid else ""
    fallback_fn = ""
    if path.lower() in cf_fallback_map:
        fb_id, fb_name = cf_fallback_map[path.lower()]
        fallback_fid = fallback_fid or fb_id
        fallback_fn = fb_name
    elif fallback_fid and target_mod_name:
        stem = Path(target_mod_name).stem
        fallback_fn = f"{stem}.zip"

    if fallback_fid and fallback_fn:
        s_id = str(fallback_fid)
        part1 = s_id if len(s_id) <= 4 else s_id[:4]
        part2 = "0" if len(s_id) <= 4 else (s_id[4:].lstrip("0") or "0")
        cdn_url = f"https://edge.forgecdn.net/files/{part1}/{part2}/{urllib.parse.quote(fallback_fn)}"
        validate_https_url(cdn_url, allow_fragment=False, purpose="ForgeCDN 폴백 다운로드 URL 검증")
        try:
            r_cdn = safe_https_get(cdn_url, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=timeout)
            try:
                status_ok = r_cdn.status_code == 200
            finally:
                r_cdn.close()
            if status_ok:
                fn_ver = extract_version_from_filename(fallback_fn)
                return {
                    "status": "free_direct",
                    "title": fallback_fn,
                    "version": fn_ver.lstrip("vV") if fn_ver else "",
                    "file_name": fallback_fn,
                    "download_url": cdn_url,
                    "page_url": url,
                }
        except NetworkSecurityError:
            raise
        except Exception:
            pass

    return None


def _inspect_itchio_mod_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """Itch.io 모드 배포 페이지에서 csrf_token 기반 2단계 API(HTTPS 전용)를 통해 무료 다운로드 파일 URL 및 최신 버전을 추출합니다."""
    base_url = url.split("?")[0].rstrip("/")
    validate_https_url(base_url, allow_fragment=False, purpose="Itch.io 배포 페이지 조회")
    req_timeout = max(timeout, 12)
    try:
        with SafeHttpsSession() as sess:
            sess.headers.update({"User-Agent": headers["User-Agent"]})
            r1 = sess.get(base_url, timeout=req_timeout)
            if r1.status_code != 200:
                return None

            m_page_ver = (
                re.search(r"Last updated:\s*(v?[0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z0-9]*)", r1.text, flags=re.IGNORECASE)
                or re.search(r">\s*(v[0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z0-9]*)\s*[-–:]", r1.text, flags=re.IGNORECASE)
            )
            page_ver = m_page_ver.group(1).lstrip("vV") if m_page_ver else ""

            csrf1 = re.search(r'name=["\']csrf_token["\']\s+value=["\']([^"\']+)["\']', r1.text)
            if not csrf1:
                return {"status": "browser_required", "version": page_ver, "page_url": base_url} if page_ver else None

            r2 = sess.post(f"{base_url}/download_url", data={"csrf_token": csrf1.group(1)}, timeout=req_timeout)
            if r2.status_code != 200:
                return {"status": "browser_required", "version": page_ver, "page_url": base_url} if page_ver else None
            dl_page_url = r2.json().get("url")
            if not dl_page_url:
                return {"status": "browser_required", "version": page_ver, "page_url": base_url} if page_ver else None
            validate_https_url(dl_page_url, allow_fragment=True, purpose="Itch.io 다운로드 페이지 URL")

            r3 = sess.get(dl_page_url, timeout=req_timeout)
            if r3.status_code != 200:
                return {"status": "browser_required", "version": page_ver, "page_url": base_url} if page_ver else None

            csrf2 = re.search(r'name=["\']csrf_token["\']\s+value=["\']([^"\']+)["\']', r3.text) or csrf1

            # 업로드 항목별 파일명 및 upload_id 매칭
            soup = BeautifulSoup(r3.text, "html.parser")
            upload_candidates: List[Tuple[int, str, str]] = []
            raw_upload_list: List[Tuple[str, str]] = []
            t_mod_low = (target_mod_name or "").lower()
            for up_div in soup.find_all("div", class_="upload"):
                btn = up_div.find("a", attrs={"data-upload_id": True})
                name_el = up_div.find(class_="name")
                if btn and name_el:
                    uid = str(btn["data-upload_id"])
                    fname = name_el.get("title") or name_el.get_text(strip=True)
                    raw_upload_list.append((fname, uid))
                    score = _match_score_mod_name(target_mod_name, fname)
                    if t_mod_low and fname.lower() == t_mod_low:
                        score += 300
                    elif "limits" in fname.lower() and "limits" in t_mod_low:
                        score += 40
                    if "limits" not in fname.lower() and "limits" not in t_mod_low:
                        score += 20
                    if "optional" not in fname.lower() and "optional" not in t_mod_low:
                        score += 20
                    upload_candidates.append((score, fname, uid))

            if not upload_candidates:
                raw_uids = re.findall(r'data-upload_id="(\d+)"', r3.text)
                raw_names = re.findall(r'class="name"[^>]*>([^<]+)<', r3.text)
                for idx, uid in enumerate(raw_uids):
                    fname = raw_names[idx] if idx < len(raw_names) else f"{target_mod_name}.zip"
                    raw_upload_list.append((fname, uid))
                    score = _match_score_mod_name(target_mod_name, fname)
                    upload_candidates.append((score, fname, uid))

            if not upload_candidates:
                return {"status": "browser_required", "version": page_ver, "page_url": base_url} if page_ver else None

            upload_candidates.sort(key=lambda x: x[0], reverse=True)
            _, best_fn, best_uid = upload_candidates[0]

            r4 = sess.post(
                f"{base_url}/file/{best_uid}?source=game_download",
                data={"csrf_token": csrf2.group(1)},
                timeout=req_timeout,
            )
            if r4.status_code == 200:
                direct_dl = r4.json().get("url")
                if direct_dl:
                    validate_https_url(direct_dl, allow_fragment=True, purpose="Itch.io 직접 다운로드 URL")
                    disp_title = best_fn
                    fn_ver = extract_version_from_filename(best_fn)
                    if not best_fn.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                        try:
                            r_cd = sess.get(direct_dl, stream=True, timeout=6)
                            try:
                                cd_hdr = r_cd.headers.get("Content-Disposition") or ""
                            finally:
                                r_cd.close()
                            m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr, flags=re.IGNORECASE)
                            if m_cd:
                                real_fn = urllib.parse.unquote(m_cd.group(1).strip())
                                if real_fn:
                                    best_fn = real_fn
                                    fn_ver = fn_ver or extract_version_from_filename(best_fn)
                        except NetworkSecurityError:
                            raise
                        except Exception:
                            pass
                        if not best_fn.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                            best_fn = re.sub(r'[<>:"/\\|?*]+', "_", best_fn).strip() + ".zip"
                    ver_str = page_ver or (fn_ver.lstrip("vV") if fn_ver else "")
                    variant_choices: List[Dict[str, str]] = []
                    if "limits" in t_mod_low:
                        for cand_fn, cand_uid in raw_upload_list:
                            c_low = cand_fn.lower()
                            if "limits" not in c_low:
                                continue
                            if "1.75x" in c_low or "increased" in c_low:
                                v_lbl = "Limits 1.75x Increased (체형 한계치 1.75배 확장 애드온 - 택1)"
                            elif "3.00x" in c_low or "exaggerated" in c_low:
                                v_lbl = "Limits 3.00x Exaggerated (체형 한계치 3.00배 확장 애드온 - 택1)"
                            elif "5.00x" in c_low or "extreme" in c_low:
                                v_lbl = "Limits 5.00x Extreme (체형 한계치 5.00배 확장 애드온 - 택1)"
                            else:
                                v_lbl = "Fitness Controls Limits Addon (택1)"
                            v_dl = (
                                direct_dl
                                if cand_uid == best_uid
                                else f"{base_url}#itchio_upload_id={cand_uid}&file_name={urllib.parse.quote(cand_fn)}"
                            )
                            variant_choices.append({
                                "file_name": cand_fn,
                                "download_url": v_dl,
                                "label": v_lbl,
                            })

                    all_files_list: List[Tuple[str, str]] = [(best_fn, direct_dl)]
                    return {
                        "status": "free_direct",
                        "title": disp_title,
                        "version": ver_str,
                        "file_name": best_fn,
                        "download_url": direct_dl,
                        "page_url": base_url,
                        "all_files": all_files_list,
                        "variant_choices": variant_choices if len(variant_choices) > 1 else [],
                    }
            if page_ver:
                return {"status": "browser_required", "version": page_ver, "page_url": base_url}
    except NetworkSecurityError:
        raise
    except Exception:
        pass
    return None


def _inspect_modthesims_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """ModTheSims(modthesims.info) 배포 페이지에서 getfile.php HTTPS 다운로드 링크, 파일명 및 실제 파일 업로드 날짜를 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="ModTheSims 배포 페이지 조회")
    month_map = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }

    def _parse_mts_dates_in_text(raw_text: str) -> List[str]:
        found: List[str] = []
        if not raw_text:
            return found
        for m_dt in re.finditer(
            r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\xa0]+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s\xa0,]+(20\d{2})\b",
            raw_text,
            flags=re.IGNORECASE,
        ):
            day_i = int(m_dt.group(1))
            mon_i = month_map.get(m_dt.group(2)[:3].lower(), 0)
            yr_i = int(m_dt.group(3))
            if 1 <= day_i <= 31 and 1 <= mon_i <= 12:
                found.append(f"{yr_i:04d}.{mon_i:02d}.{day_i:02d}")
        for m_dt in re.finditer(
            r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s\xa0]+(\d{1,2})(?:st|nd|rd|th)?,[\s\xa0]+(20\d{2})\b",
            raw_text,
            flags=re.IGNORECASE,
        ):
            mon_i = month_map.get(m_dt.group(1)[:3].lower(), 0)
            day_i = int(m_dt.group(2))
            yr_i = int(m_dt.group(3))
            if 1 <= day_i <= 31 and 1 <= mon_i <= 12:
                found.append(f"{yr_i:04d}.{mon_i:02d}.{day_i:02d}")
        for m_iso in re.finditer(r"\b(20\d{2})[-./](0?[1-9]|1[0-2])[-./](0?[1-9]|[12]\d|3[01])\b", raw_text):
            found.append(f"{int(m_iso.group(1)):04d}.{int(m_iso.group(2)):02d}.{int(m_iso.group(3)):02d}")
        return found

    def _extract_node_date(node: Any) -> str:
        if node is None:
            return ""
        texts: List[str] = [node.get_text(" ", strip=True)]
        for sub in node.find_all(True):
            for attr in ("title", "datetime", "data-original-title"):
                val = sub.get(attr)
                if val:
                    texts.append(str(val))
        dates = _parse_mts_dates_in_text(" ".join(texts))
        return max(dates) if dates else ""

    try:
        r = _cached_safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
        if r.status_code != 200:
            return None

        soup = BeautifulSoup(r.text, "html.parser")
        candidates: List[Tuple[int, str, str, str]] = []
        seen_urls = set()

        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if "getfile.php" not in href:
                continue
            full_dl = urllib.parse.urljoin(url, href)
            if not is_valid_https_url(full_dl):
                log_security_warning(f"ModTheSims 내 비-HTTPS 다운로드 링크 제외: {full_dl!r}")
                continue
            if full_dl in seen_urls:
                continue
            text = a.get_text(" ", strip=True)
            if text.lower().endswith((".zip", ".rar", ".7z", ".package", ".ts4script")):
                seen_urls.add(full_dl)
                score = _match_score_mod_name(target_mod_name, text) + 25
                row_node = a.find_parent("tr") or a.find_parent(["li", "div"])
                row_date = _extract_node_date(row_node)
                candidates.append((score, text, full_dl, row_date))

        if not candidates:
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if "getfile.php" in href:
                    full_dl = urllib.parse.urljoin(url, href)
                    if not is_valid_https_url(full_dl):
                        continue
                    stem = Path(target_mod_name).stem or "ModTheSims_Download"
                    row_node = a.find_parent("tr") or a.find_parent(["li", "div"])
                    row_date = _extract_node_date(row_node)
                    candidates.append((10, f"{stem}.zip", full_dl, row_date))
                    break

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[0], reverse=True)
        _, best_fn, best_dl, best_row_date = candidates[0]
        validate_https_url(best_dl, allow_fragment=True, purpose="ModTheSims 다운로드 URL 검증")

        raw_page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
        page_title = re.sub(r"^Mod\s+The\s+Sims\s*[-–:]\s*", "", raw_page_title, flags=re.IGNORECASE).strip()

        fn_ver = (
            extract_version_from_filename(best_fn)
            or extract_version_from_filename(page_title)
            or extract_version_from_filename(url)
        )
        ver_str = fn_ver.lstrip("vV") if fn_ver else ""
        target_ver = extract_version_from_filename(target_mod_name or "").lstrip("vV")
        if ver_str.endswith(".0") and target_ver and ver_str[:-2] == target_ver:
            ver_str = target_ver

        if not ver_str:
            # 1순위: #files 테이블 전체 첨부 파일 행(<tr>) 중 가장 최근 업로드 날짜 (다중 파일 모드에서 구버전 대표 파일 날짜 오인 방지)
            latest_row_date = max((c[3] for c in candidates if c[3]), default="")
            if latest_row_date or best_row_date:
                ver_str = latest_row_date or best_row_date
            else:
                # 2순위: 댓글/프로필/타 모드 추천 영역이 아닌 공식 게시물 메타데이터(Updated / Uploaded 라벨 바로 뒤)에서만 날짜 추출
                meta_dates: List[str] = []
                for msg_el in soup.select("div.message-body"):
                    el_txt = msg_el.get_text(" ", strip=True)
                    m_upd = re.search(
                        r"\bUpdated\s*:\s*([^\n]{5,40})",
                        el_txt,
                        flags=re.IGNORECASE,
                    )
                    if m_upd:
                        meta_dates.extend(_parse_mts_dates_in_text(m_upd.group(1)))
                if not meta_dates:
                    for msg_el in soup.select("div.message-body"):
                        el_txt = msg_el.get_text(" ", strip=True)
                        m_upl = re.search(
                            r"\bUploaded\s*:\s*([^\n]{5,40})",
                            el_txt,
                            flags=re.IGNORECASE,
                        )
                        if m_upl:
                            meta_dates.extend(_parse_mts_dates_in_text(m_upl.group(1)))
                if meta_dates:
                    ver_str = max(meta_dates)

        all_files_list = [(fn, dl) for _, fn, dl, _ in candidates]
        return {
            "status": "free_direct",
            "title": page_title or best_fn,
            "version": ver_str,
            "file_name": best_fn,
            "download_url": best_dl,
            "page_url": url,
            "all_files": all_files_list,
        }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_simfileshare_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """SimFileShare(simfileshare.net/download/ID 또는 /folder/ID) 링크를 HTTPS 직접 다운로드 URL(?dl)로 변환하고 실제 파일명을 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="SimFileShare 페이지 조회")
    # 1) SimFileShare 폴더 공유 링크(/folder/ID)인 경우 내부 파일 목록에서 대상 모드와 가장 일치하는 파일 선택
    if "/folder/" in url.lower():
        try:
            r_f = _cached_safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
            if r_f.status_code == 200:
                soup_f = BeautifulSoup(r_f.text, "html.parser")
                f_cands: List[Tuple[int, str, str]] = []
                for a in soup_f.find_all("a", href=True):
                    m_dl = re.search(r"/download/(\d+)", a["href"])
                    if m_dl:
                        fid = m_dl.group(1)
                        fn_txt = a.get_text(" ", strip=True)
                        if fn_txt:
                            f_cands.append((_match_score_mod_name(target_mod_name, fn_txt) + 20, fn_txt, fid))
                if f_cands:
                    f_cands.sort(key=lambda x: x[0], reverse=True)
                    _, best_fn_txt, best_fid = f_cands[0]
                    url = f"https://www.simfileshare.net/download/{best_fid}/"
        except NetworkSecurityError:
            raise
        except Exception:
            pass

    m_id = re.search(r"simfileshare\.net/download/(\d+)", url, flags=re.IGNORECASE)
    if not m_id:
        return None
    sfs_id = m_id.group(1)
    cdn_dl = f"https://simfileshare.net/download/{sfs_id}/?dl"
    alt_cdn_dl = f"https://cdn.simfileshare.net/download/{sfs_id}/?dl"
    try:
        status_code = 0
        cd_hdr = ""
        ct_hdr = ""
        last_mod_hdr = ""
        final_dl = cdn_dl
        for cand_dl in (cdn_dl, alt_cdn_dl):
            r = safe_https_get(cand_dl, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=timeout)
            try:
                status_code = r.status_code
                cd_hdr = r.headers.get("Content-Disposition") or ""
                ct_hdr = (r.headers.get("Content-Type") or "").lower()
                last_mod_hdr = r.headers.get("Last-Modified") or ""
                final_dl = r.url or cand_dl
            finally:
                r.close()
            if status_code == 200 and (cd_hdr or "html" not in ct_hdr):
                break
        if status_code != 200:
            return None
        validate_https_url(final_dl, allow_fragment=True, purpose="SimFileShare 최종 다운로드 URL")
        fname = ""
        m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr, flags=re.IGNORECASE)
        if m_cd:
            fname = urllib.parse.unquote(m_cd.group(1).strip())
        if not fname:
            if "zip" in ct_hdr:
                stem = Path(target_mod_name).stem if target_mod_name else f"sfs_{sfs_id}"
                fname = f"{stem}.zip"
            elif "rar" in ct_hdr:
                stem = Path(target_mod_name).stem if target_mod_name else f"sfs_{sfs_id}"
                fname = f"{stem}.rar"
            elif "7z" in ct_hdr:
                stem = Path(target_mod_name).stem if target_mod_name else f"sfs_{sfs_id}"
                fname = f"{stem}.7z"
            elif "html" in ct_hdr:
                fname = f"sfs_{sfs_id}.zip"
            else:
                fname = target_mod_name if "." in target_mod_name else f"sfs_{sfs_id}.package"
        fn_ver = extract_version_from_filename(fname)
        ver_str = fn_ver.lstrip("vV") if fn_ver else ""
        if not ver_str and last_mod_hdr:
            cat_sfs = check_known_catalog(target_mod_name) or check_known_catalog(fname) or {}
            cat_sfs_ver = str(cat_sfs.get("version") or "").strip().lstrip("vV")
            has_explicit_non_date_ver = bool(
                cat_sfs_ver and not re.match(r"^20\d{2}\.\d{2}\.\d{2}$", cat_sfs_ver)
            )
            if not has_explicit_non_date_ver:
                try:
                    dt_sfs = email.utils.parsedate_to_datetime(last_mod_hdr)
                    if dt_sfs is not None:
                        utc_str = dt_sfs.astimezone(datetime.timezone.utc).strftime("%Y.%m.%d")
                        kst_str = dt_sfs.astimezone(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y.%m.%d")
                        ver_str = cat_sfs_ver if cat_sfs_ver in (utc_str, kst_str) else kst_str
                except Exception:
                    pass
        return {
            "status": "free_direct",
            "title": fname,
            "version": ver_str,
            "file_name": fname,
            "download_url": final_dl,
            "page_url": f"https://www.simfileshare.net/download/{sfs_id}/",
        }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_mediafire_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """MediaFire 파일 공유 페이지(mediafire.com/file/... 및 /file_premium/...)에서 HTTPS 직접 다운로드 링크와 파일명을 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="MediaFire 페이지 조회")
    try:
        r = safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=timeout)
        try:
            if r.status_code != 200:
                return None

            ctype = (r.headers.get("Content-Type") or "").lower()
            cd_hdr = r.headers.get("Content-Disposition") or ""
            final_u = r.url or url
            validate_https_url(final_u, allow_fragment=True, purpose="MediaFire 응답 URL 검증")

            # 1) file_premium 링크 등 이미 직접 다운로드 스트림(download*.mediafire.com)으로 리다이렉트된 경우
            if "text/html" not in ctype or "download" in urllib.parse.urlparse(final_u).netloc.lower() or "attachment" in cd_hdr.lower():
                fname = ""
                m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr, flags=re.IGNORECASE)
                if m_cd:
                    fname = urllib.parse.unquote(m_cd.group(1).strip())
                if not fname or "." not in fname:
                    for cand_u in (final_u, url):
                        parts = [p for p in urllib.parse.unquote(urllib.parse.urlparse(cand_u).path).split("/") if p and p.lower() != "file"]
                        if parts and "." in parts[-1]:
                            fname = parts[-1]
                            break
                if not fname or "." not in fname:
                    fname = target_mod_name if "." in target_mod_name else "mediafire_mod.zip"
                fn_ver = extract_version_from_filename(fname) or (
                    f"v{re.search(r'(\d+_\d+_\d+)', fname).group(1).replace('_', '.')}"
                    if re.search(r"(\d+_\d+_\d+)", fname)
                    else ""
                )
                return {
                    "status": "free_direct",
                    "title": fname,
                    "version": fn_ver.lstrip("vV") if fn_ver else "",
                    "file_name": fname,
                    "download_url": final_u,
                    "page_url": url,
                }

            # 2) HTML 페이지인 경우 최대 2MB 및 경과 시간 제한 내에서 본문 읽기
            html_chunks: List[bytes] = []
            read_bytes = 0
            started_at = time.monotonic()
            for chunk in r.iter_content(chunk_size=16384):
                if time.monotonic() - started_at > 15.0:
                    raise TimeoutError("MediaFire 페이지 본문 수신 시간 초과")
                if chunk:
                    html_chunks.append(chunk)
                    read_bytes += len(chunk)
                    if read_bytes >= 2 * 1024 * 1024:
                        break
            html_text = b"".join(html_chunks).decode(r.encoding or "utf-8", errors="ignore")
        finally:
            r.close()

        m_dl = re.search(r'href=["\'](https?://download\d*\.mediafire\.com/[^"\']+)["\']', html_text)
        if not m_dl:
            return None
        direct_dl = m_dl.group(1).strip()
        validate_https_url(direct_dl, allow_fragment=True, purpose="MediaFire 직접 다운로드 링크")
        fname = urllib.parse.unquote(direct_dl.split("/")[-1].split("?")[0])
        if not fname or "." not in fname:
            fname = target_mod_name if "." in target_mod_name else "mediafire_mod.zip"
        fn_ver = extract_version_from_filename(fname)
        return {
            "status": "free_direct",
            "title": fname,
            "version": fn_ver.lstrip("vV") if fn_ver else "",
            "file_name": fname,
            "download_url": direct_dl,
            "page_url": url,
        }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_google_drive_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """Google Drive 파일 공유 링크(drive.google.com/file/d/ID 등)를 HTTPS 직접 다운로드 URL로 변환하고 실제 파일명을 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="Google Drive 페이지 조회")
    m_id = re.search(r"/file/d/([a-zA-Z0-9_-]+)", url) or re.search(r"[?&]id=([a-zA-Z0-9_-]+)", url)
    if not m_id:
        return None
    file_id = m_id.group(1)
    direct_dl = f"https://drive.google.com/uc?export=download&id={file_id}"
    try:
        r = safe_https_get(direct_dl, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=timeout)
        try:
            status_code = r.status_code
            cd_hdr = r.headers.get("Content-Disposition") or ""
        finally:
            r.close()
        if status_code != 200:
            return None
        fname = ""
        m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr, flags=re.IGNORECASE)
        if m_cd:
            fname = urllib.parse.unquote(m_cd.group(1).strip())
        if not fname or "." not in fname:
            fname = target_mod_name if "." in target_mod_name else f"gdrive_{file_id}.zip"
        fn_ver = extract_version_from_filename(fname)
        return {
            "status": "free_direct",
            "title": fname,
            "version": fn_ver.lstrip("vV") if fn_ver else "",
            "file_name": fname,
            "download_url": direct_dl,
            "page_url": url,
        }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_dropbox_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """Dropbox 파일 공유 링크(dropbox.com/scl/fi/... 등)에서 HTTPS dl=1 직접 다운로드 URL과 실제 파일명을 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="Dropbox 페이지 조회")
    try:
        if "dl=0" in url:
            direct_dl = url.replace("dl=0", "dl=1")
        elif "dl=1" in url:
            direct_dl = url
        elif "?" in url:
            direct_dl = f"{url}&dl=1"
        else:
            direct_dl = f"{url}&dl=1"
        validate_https_url(direct_dl, allow_fragment=True, purpose="Dropbox 직접 다운로드 URL")

        path_part = urllib.parse.unquote(urllib.parse.urlparse(url).path.split("/")[-1])
        fname = path_part if "." in path_part else ""

        r = safe_https_get(direct_dl, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=timeout)
        remote_file_size = 0
        try:
            status_code = r.status_code
            cd_hdr = r.headers.get("Content-Disposition") or ""
            cl_raw = str(r.headers.get("Content-Length") or "").strip()
            if cl_raw.isdigit():
                remote_file_size = int(cl_raw)
        finally:
            r.close()
        if status_code != 200:
            return None
        m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr, flags=re.IGNORECASE)
        if m_cd:
            cd_name = urllib.parse.unquote(m_cd.group(1).strip())
            if cd_name and "." in cd_name:
                fname = cd_name
        if not fname:
            fname = target_mod_name if "." in target_mod_name else "dropbox_mod.zip"
        fn_ver = extract_version_from_filename(fname)
        return {
            "status": "free_direct",
            "title": fname,
            "version": fn_ver.lstrip("vV") if fn_ver else "",
            "file_name": fname,
            "download_url": direct_dl,
            "page_url": url,
            "remote_file_size": remote_file_size,
        }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_wickedcc_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """Wicked.cc 모드/애니메이션 배포 페이지(wicked.cc/mods/..., wicked.cc/animations/...)에서
    보안 HTTPS 세션 및 Referer를 유지하여 모든 직접 다운로드 URL(files.wicked.cc)과 파일명을 추출합니다.
    """
    validate_https_url(url, allow_fragment=True, purpose="Wicked.cc 페이지 조회")
    try:
        with SafeHttpsSession() as sess:
            sess.headers.update({"User-Agent": headers["User-Agent"]})
            r1 = sess.get(url, timeout=timeout)
            if r1.status_code != 200:
                return None
            soup = BeautifulSoup(r1.text, "html.parser")
            title_str = soup.title.get_text(" ", strip=True) if soup.title else ""

            dl_hrefs: List[str] = []
            for a in soup.find_all("a", href=True):
                href = urllib.parse.urljoin(url, a["href"].strip())
                if "/download/" in href.lower() and is_valid_https_url(href) and href not in dl_hrefs:
                    dl_hrefs.append(href)
            if not dl_hrefs:
                return None

            resolved_files: List[Tuple[str, str]] = []
            seen_dls: set[str] = set()
            for dl_href in dl_hrefs[:12]:
                try:
                    r2 = sess.get(dl_href, headers={"Referer": url}, stream=True, timeout=timeout)
                    try:
                        final_dl = r2.url
                    finally:
                        r2.close()
                except NetworkSecurityError:
                    raise
                except Exception:
                    continue
                if not final_dl or final_dl.rstrip("/") == "https://wicked.cc" or final_dl in seen_dls:
                    continue
                validate_https_url(final_dl, allow_fragment=True, purpose="Wicked.cc 최종 다운로드 URL")
                seen_dls.add(final_dl)

                fname = urllib.parse.unquote_plus(urllib.parse.urlparse(final_dl).path.split("/")[-1])
                fname = re.sub(r"\s+", " ", fname).strip()
                if not fname or "." not in fname:
                    fname = f"{Path(target_mod_name).stem or 'wickedcc_mod'}.zip"
                resolved_files.append((fname, final_dl))

            if not resolved_files:
                return None

            cat_hit_ll = check_known_catalog(target_mod_name, is_ww_animation_hint=True)
            pref_arch = str(cat_hit_ll.get("preferred_archive_name") or "").strip() if isinstance(cat_hit_ll, dict) else ""
            if pref_arch:
                pref_low = pref_arch.lower()
                pref_clean = re.sub(r"[^a-z0-9]", "", pref_low)
                matched_pref = next(
                    (
                        pair for pair in resolved_files
                        if pair[0].strip().lower() == pref_low
                        or (pref_clean and re.sub(r"[^a-z0-9]", "", pair[0].lower()) == pref_clean)
                    ),
                    None,
                )
                if matched_pref is not None:
                    resolved_files = [matched_pref]

            scored = sorted(
                resolved_files,
                key=lambda pair: (_match_score_mod_name(target_mod_name, pair[0]), -resolved_files.index(pair)),
                reverse=True,
            )
            best_fn, best_dl = scored[0]
            fn_ver = extract_version_from_filename(best_fn) or extract_version_from_filename(title_str)
            return {
                "status": "free_direct",
                "title": title_str or best_fn,
                "version": fn_ver.lstrip("vV") if fn_ver else "",
                "file_name": best_fn,
                "download_url": best_dl,
                "all_files": resolved_files,
                "page_url": url,
            }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_loverslab_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """LoversLab 배포 페이지(loverslab.com/files/file/...)에서 IPS4 표준 do=download 흐름을 통해
    직접 다운로드 URL과 파일명·버전을 추출합니다. (접속 차단 또는 로그인 요구 시 None 반환 → 수동 확인 폴백)
    """
    validate_https_url(url, allow_fragment=True, purpose="LoversLab 페이지 조회")
    try:
        with SafeHttpsSession() as sess:
            sess.headers.update({"User-Agent": headers["User-Agent"]})
            r1 = sess.get(url, timeout=timeout)
            if r1.status_code != 200:
                return None

            soup = BeautifulSoup(r1.text, "html.parser")
            title_str = soup.title.get_text(" ", strip=True) if soup.title else ""

            dl_triggers: List[str] = []
            for a in soup.find_all("a", href=True):
                href = urllib.parse.urljoin(url, a["href"].strip())
                h_low = href.lower()
                a_txt_low = a.get_text(" ", strip=True).lower()
                if (
                    ("do=download" in h_low or "download this file" in a_txt_low)
                    and is_valid_https_url(href)
                    and href not in dl_triggers
                ):
                    dl_triggers.append(href)
            if not dl_triggers:
                return None

            def _extract_cd_filename(cd_hdr: str, final_u: str) -> str:
                m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr or "", flags=re.IGNORECASE)
                if m_cd:
                    cand = urllib.parse.unquote(m_cd.group(1).strip())
                    if cand:
                        return cand
                tail = urllib.parse.unquote_plus(urllib.parse.urlparse(final_u).path.split("/")[-1])
                return re.sub(r"\s+", " ", tail).strip()

            def _is_direct_mod_response(resp_obj: Any) -> bool:
                ctype_low = (resp_obj.headers.get("Content-Type") or "").lower()
                cd_low = (resp_obj.headers.get("Content-Disposition") or "").lower()
                fn_low = _extract_cd_filename(resp_obj.headers.get("Content-Disposition") or "", resp_obj.url or "").lower()
                return bool(
                    "attachment" in cd_low
                    or fn_low.endswith((".package", ".ts4script", ".zip", ".rar", ".7z"))
                    or ("text/html" not in ctype_low and ("application/" in ctype_low or "octet-stream" in ctype_low))
                )

            resolved_files: List[Tuple[str, str]] = []
            r2 = sess.get(dl_triggers[0], headers={"Referer": url}, stream=True, timeout=timeout)
            try:
                if r2.status_code != 200:
                    return None
                final_u2 = r2.url or dl_triggers[0]
                if _is_direct_mod_response(r2):
                    validate_https_url(final_u2, allow_fragment=True, purpose="LoversLab 직접 다운로드 URL")
                    fname = _extract_cd_filename(r2.headers.get("Content-Disposition") or "", final_u2)
                    if not fname or "." not in fname:
                        fname = f"{Path(target_mod_name).stem or 'loverslab_mod'}.zip"
                    resolved_files.append((fname, final_u2))
                else:
                    html_chunks: List[bytes] = []
                    read_b = 0
                    for ch in r2.iter_content(chunk_size=16384):
                        if ch:
                            html_chunks.append(ch)
                            read_b += len(ch)
                            if read_b >= 1024 * 1024:
                                break
                    dl_html = b"".join(html_chunks).decode(r2.encoding or "utf-8", errors="ignore")
                    soup_dl = BeautifulSoup(dl_html, "html.parser")
                    for a_f in soup_dl.find_all("a", href=True):
                        href_f = urllib.parse.urljoin(final_u2, a_f["href"].strip())
                        hf_low = href_f.lower()
                        if not is_valid_https_url(href_f):
                            continue
                        if ("do=download" in hf_low and ("confirm=1" in hf_low or "&r=" in hf_low)) or hf_low.endswith(
                            (".package", ".ts4script", ".zip", ".rar", ".7z")
                        ):
                            cand_fn = ""
                            cur_el = a_f
                            for _ in range(5):
                                if cur_el is None:
                                    break
                                tag_name = getattr(cur_el, "name", "") or ""
                                if tag_name in ("ul", "ol", "table", "tbody", "section", "main", "body", "html", "[document]"):
                                    break
                                if cur_el is a_f or tag_name in ("li", "tr", "div"):
                                    txt_cand = cur_el.get_text(" ", strip=True)
                                    m_fn = re.search(
                                        r"([A-Za-z0-9_\-\(\)\[\]!\.\s]+\.(?:package|ts4script|zip|rar|7z))",
                                        txt_cand,
                                        flags=re.IGNORECASE,
                                    )
                                    if m_fn:
                                        cand_fn = m_fn.group(1).strip()
                                        break
                                if tag_name in ("li", "tr"):
                                    break
                                cur_el = cur_el.parent
                            if not cand_fn:
                                url_tail = urllib.parse.unquote_plus(urllib.parse.urlparse(href_f).path.split("/")[-1])
                                if url_tail.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                                    cand_fn = url_tail
                            if not cand_fn:
                                cand_fn = f"{Path(target_mod_name).stem or 'loverslab_mod'}.package"
                            if all(ex_dl != href_f for _, ex_dl in resolved_files):
                                resolved_files.append((cand_fn, href_f))
            finally:
                r2.close()

            if not resolved_files:
                return None

            cat_hit_ll = check_known_catalog(target_mod_name, is_ww_animation_hint=True)
            pref_arch = str(cat_hit_ll.get("preferred_archive_name") or "").strip() if isinstance(cat_hit_ll, dict) else ""
            if pref_arch:
                pref_low = pref_arch.lower()
                pref_clean = re.sub(r"[^a-z0-9]", "", pref_low)
                matched_pref = next(
                    (
                        pair for pair in resolved_files
                        if pair[0].strip().lower() == pref_low
                        or (pref_clean and re.sub(r"[^a-z0-9]", "", pair[0].lower()) == pref_clean)
                    ),
                    None,
                )
                if matched_pref is not None:
                    resolved_files = [matched_pref]

            scored = sorted(
                resolved_files,
                key=lambda pair: (_match_score_mod_name(target_mod_name, pair[0]), -resolved_files.index(pair)),
                reverse=True,
            )
            best_fn, best_dl = scored[0]
            validate_https_url(best_dl, allow_fragment=True, purpose="LoversLab 최종 다운로드 URL")
            fn_ver = extract_version_from_filename(best_fn) or extract_version_from_filename(title_str)
            return {
                "status": "free_direct",
                "title": title_str or best_fn,
                "version": fn_ver.lstrip("vV") if fn_ver else "",
                "file_name": best_fn,
                "download_url": best_dl,
                "all_files": resolved_files,
                "page_url": url,
            }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_kemono_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """Kemono 포스트 페이지(kemono.cr/<service>/user/.../post/...)에서
    Downloads 섹션의 첨부 링크 또는 /api/v1 엔드포인트를 통해 모드/애니메이션 파일 다운로드 URL을 추출합니다.
    """
    validate_https_url(url, allow_fragment=True, purpose="Kemono 포스트 페이지 조회")
    allowed_exts = (".package", ".ts4script", ".zip", ".rar", ".7z")
    parsed_u = urllib.parse.urlparse(url)
    base_origin = f"{parsed_u.scheme}://{parsed_u.netloc}"
    try:
        with SafeHttpsSession() as sess:
            sess.headers.update({"User-Agent": headers["User-Agent"]})
            r1 = sess.get(url, timeout=timeout)
            if r1.status_code != 200:
                return None

            soup = BeautifulSoup(r1.text, "html.parser")
            title_str = soup.title.get_text(" ", strip=True) if soup.title else ""

            resolved_files: List[Tuple[str, str]] = []
            seen_dls: set[str] = set()

            for a in soup.find_all("a", href=True):
                href_raw = a["href"].strip()
                if not href_raw:
                    continue
                href_abs = urllib.parse.urljoin(url, href_raw)
                if not is_valid_https_url(href_abs):
                    continue
                parsed_href = urllib.parse.urlparse(href_abs)
                qs = urllib.parse.parse_qs(parsed_href.query)
                q_fname = urllib.parse.unquote((qs.get("f") or [""])[0]).strip()
                a_cls = " ".join(a.get("class") or []).lower()
                a_txt = re.sub(r"^\s*download\s+", "", a.get_text(" ", strip=True), flags=re.IGNORECASE).strip()
                url_tail = urllib.parse.unquote_plus(parsed_href.path.split("/")[-1]).strip()

                cand_fn = ""
                for fn_probe in (q_fname, a_txt, url_tail):
                    if fn_probe and fn_probe.lower().endswith(allowed_exts):
                        cand_fn = re.sub(r"\s+", " ", fn_probe).strip()
                        break

                if not cand_fn:
                    continue
                is_attach_link = (
                    "post__attachment-link" in a_cls
                    or "/data/" in parsed_href.path.lower()
                    or url_tail.lower().endswith(allowed_exts)
                )
                if not is_attach_link:
                    continue
                if href_abs not in seen_dls:
                    seen_dls.add(href_abs)
                    resolved_files.append((cand_fn, href_abs))

            if not resolved_files:
                m_post = re.match(r"^/([^/]+)/user/([^/]+)/post/([^/?#]+)", parsed_u.path)
                if m_post:
                    service, user_id, post_id = m_post.groups()
                    api_url = f"{base_origin}/api/v1/{service}/user/{user_id}/post/{post_id}"
                    validate_https_url(api_url, purpose="Kemono 포스트 API 조회")
                    r_api = sess.get(
                        api_url,
                        headers={"Referer": url, "Accept": "text/css"},
                        timeout=timeout,
                    )
                    if r_api.status_code == 200:
                        try:
                            payload = r_api.json() if hasattr(r_api, "json") else json.loads(r_api.text)
                        except Exception:
                            payload = None
                        post_obj = (
                            payload.get("post")
                            if isinstance(payload, dict) and isinstance(payload.get("post"), dict)
                            else payload
                        )
                        if isinstance(post_obj, dict):
                            title_str = str(post_obj.get("title") or title_str).strip()
                            entries: List[Dict[str, Any]] = []
                            if isinstance(post_obj.get("attachments"), list):
                                entries.extend(x for x in post_obj["attachments"] if isinstance(x, dict))
                            if isinstance(post_obj.get("file"), dict):
                                entries.append(post_obj["file"])
                            for ent in entries:
                                raw_path = str(ent.get("path") or "").strip()
                                if not raw_path:
                                    continue
                                raw_name = str(ent.get("name") or raw_path.split("/")[-1]).strip()
                                if not raw_name.lower().endswith(allowed_exts):
                                    continue
                                norm_path = raw_path if raw_path.startswith("/") else f"/{raw_path}"
                                if not norm_path.lower().startswith("/data/"):
                                    norm_path = f"/data{norm_path}"
                                dl_u = f"{base_origin}{norm_path}?f={urllib.parse.quote(raw_name)}"
                                if is_valid_https_url(dl_u) and dl_u not in seen_dls:
                                    seen_dls.add(dl_u)
                                    resolved_files.append((raw_name, dl_u))

            if not resolved_files:
                return None

            cat_hit_km = check_known_catalog(target_mod_name, is_ww_animation_hint=True)
            pref_arch = str(cat_hit_km.get("preferred_archive_name") or "").strip() if isinstance(cat_hit_km, dict) else ""
            if pref_arch:
                pref_low = pref_arch.lower()
                pref_clean = re.sub(r"[^a-z0-9]", "", pref_low)
                matched_pref = next(
                    (
                        pair for pair in resolved_files
                        if pair[0].strip().lower() == pref_low
                        or (pref_clean and re.sub(r"[^a-z0-9]", "", pair[0].lower()) == pref_clean)
                    ),
                    None,
                )
                if matched_pref is not None:
                    resolved_files = [matched_pref]

            scored = sorted(
                resolved_files,
                key=lambda pair: (_match_score_mod_name(target_mod_name, pair[0]), -resolved_files.index(pair)),
                reverse=True,
            )
            best_fn, best_dl = scored[0]
            validate_https_url(best_dl, allow_fragment=True, purpose="Kemono 최종 다운로드 URL")
            fn_ver = extract_version_from_filename(best_fn) or extract_version_from_filename(title_str)
            return {
                "status": "free_direct",
                "title": title_str or best_fn,
                "version": fn_ver.lstrip("vV") if fn_ver else "",
                "file_name": best_fn,
                "download_url": best_dl,
                "all_files": resolved_files,
                "page_url": url,
            }
    except NetworkSecurityError:
        raise
    except Exception:
        return None


def _inspect_dcinside_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """디시인사이드(gall.dcinside.com) 게시글에서 첨부된 모드/압축 파일 또는 본문 내 HTTPS 배포 링크를 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="디시인사이드 게시글 조회")
    try:
        r = _cached_safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
        if r.status_code != 200:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        title_el = soup.select_one(".title_subject")
        post_title = title_el.get_text(" ", strip=True) if title_el else ""
        title_ver = extract_version_from_filename(post_title)

        write_div = soup.select_one(".write_div") or soup
        dc_log_ver = ""
        base_sem_ver = ""
        base_ver_date = ""
        hotfix_count = 0
        for line_txt in write_div.get_text("\n", strip=True).splitlines():
            m_hdr = re.match(
                r"^\s*(\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2})\s*[\)\]]\s*(.*)$",
                line_txt.strip(),
            )
            if not m_hdr:
                continue
            date_part, rest = m_hdr.group(1), m_hdr.group(2)
            # 본문 줄 내 날짜 표기를 먼저 제외한 뒤 시맨틱 버전 탐색
            rest_clean = re.sub(
                r"\b(?:20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}|2\d[.\-/][01]\d[.\-/][0-3]\d)\b",
                " ",
                rest,
            )
            sem_cands: List[str] = []
            for m_v in re.finditer(
                r"(?:v|ver|version)\s*\.?\s*([0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z]?)(?![0-9.])",
                rest_clean,
                flags=re.IGNORECASE,
            ):
                sem_cands.append(m_v.group(1))
            if not sem_cands:
                for m_v in re.finditer(
                    r"(?<![0-9.])([0-9]+\.[0-9]+\.[0-9]+[a-z]?)(?![0-9.])",
                    rest_clean,
                    flags=re.IGNORECASE,
                ):
                    sem_cands.append(m_v.group(1))
            if sem_cands:
                base_sem_ver = max(
                    sem_cands,
                    key=lambda vs: (tuple(int(p) for p in re.findall(r"\d+", vs)), vs),
                )
                base_ver_date = extract_date_from_filename(date_part)
                break
            hotfix_count += 1

        if base_sem_ver:
            if hotfix_count == 0:
                title_date = extract_date_from_filename(post_title)
                if title_date and base_ver_date and title_date > base_ver_date:
                    hotfix_count = 1
            if hotfix_count >= 1:
                dc_log_ver = f"{base_sem_ver} (핫픽스)"
            else:
                dc_log_ver = base_sem_ver

        effective_post_ver = dc_log_ver or (title_ver.lstrip("vV") if title_ver else "")
        candidates: List[Tuple[int, str, str, str, int]] = []

        # 1) 게시글 자체 첨부파일 박스(.appending_file) 내 모드/압축 파일 확인 (HTTPS 전용)
        for a_file in soup.select(".appending_file a[href]"):
            f_href = urllib.parse.urljoin(url, a_file["href"].strip())
            if not is_valid_https_url(f_href):
                continue
            f_name = a_file.get_text(" ", strip=True)
            if not f_name:
                parsed_q = urllib.parse.parse_qs(urllib.parse.urlparse(f_href).query)
                f_name = (parsed_q.get("f_no") or [""])[0]
            if f_name.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                f_ver_raw = extract_version_from_filename(f_name)
                f_ver_clean = f_ver_raw.lstrip("vV") if f_ver_raw else effective_post_ver
                score = _match_score_mod_name(target_mod_name, f_name) + 35
                candidates.append((score, f_name, f_href, f_ver_clean, 0))

        # 2) 게시글 본문(.write_div) 내 외부 공유 HTTPS 링크 확인
        seen_ext: set[str] = set()
        ext_links: List[str] = []
        for a_ext in write_div.find_all("a", href=True):
            eh = a_ext["href"].strip()
            if is_valid_https_url(eh) and "dcinside.com" not in eh.lower() and eh not in seen_ext:
                seen_ext.add(eh)
                ext_links.append(eh)

        body_text = write_div.get_text(" ", strip=True)
        for m_raw_u in re.finditer(r'https://[^\s"\'<>]+', body_text):
            ru = m_raw_u.group(0).rstrip(".,;'\")>]")
            if is_valid_https_url(ru) and "dcinside.com" not in ru.lower() and ru not in seen_ext:
                seen_ext.add(ru)
                ext_links.append(ru)

        ext_links.sort(
            key=lambda u: 0
            if any(h in u.lower() for h in ("drive.google.com", "simfileshare.net", "mediafire.com", "app.box.com", "dropbox.com"))
            else 1
        )

        for ext_u in ext_links[:5]:
            try:
                sub_res = inspect_remote_mod_page(ext_u, target_mod_name=target_mod_name, timeout=timeout, _depth=1)
            except NetworkSecurityError:
                continue
            if sub_res.get("status") == "free_direct" and sub_res.get("download_url") and is_valid_https_url(sub_res["download_url"]):
                s_fn = sub_res.get("file_name") or ""
                s_ver = sub_res.get("version") or effective_post_ver
                s_size = int(sub_res.get("remote_file_size") or 0)
                s_score = _match_score_mod_name(target_mod_name, s_fn) + 25
                if any(h in ext_u.lower() for h in ("drive.google.com", "simfileshare.net", "mediafire.com")):
                    s_score += 20
                candidates.append((s_score, s_fn, sub_res["download_url"], s_ver, s_size))

        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            _, best_fn, best_dl, best_ver, best_size = candidates[0]
            validate_https_url(best_dl, allow_fragment=True, purpose="디시인사이드 첨부/공유 다운로드 URL")
            return {
                "status": "free_direct",
                "title": post_title or best_fn,
                "version": best_ver,
                "file_name": best_fn,
                "download_url": best_dl,
                "page_url": url,
                "remote_file_size": best_size,
            }
    except NetworkSecurityError:
        raise
    except Exception:
        pass
    return None


def _inspect_naver_blog_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """네이버 블로그(blog.naver.com) 포스트에서 PostView 본문 내 첨부된 모드/압축 파일(download.blog.naver.com) 또는 외부 HTTPS 배포 링크를 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="네이버 블로그 포스트 조회")
    try:
        fetch_url = url
        log_no = ""
        m_nb = re.search(r"blog\.naver\.com/([a-zA-Z0-9_-]+)/(\d+)", url)
        if m_nb:
            blog_id, log_no = m_nb.group(1), m_nb.group(2)
            fetch_url = f"https://blog.naver.com/PostView.naver?blogId={blog_id}&logNo={log_no}"

        r = _cached_safe_https_get(fetch_url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
        if r.status_code != 200:
            return None

        soup = BeautifulSoup(r.text, "html.parser")
        meta_title = soup.find("meta", attrs={"property": "og:title"})
        post_title = (
            meta_title["content"].strip()
            if (meta_title and meta_title.get("content"))
            else (soup.title.get_text(" ", strip=True) if soup.title else "")
        )
        title_ver = extract_version_from_filename(post_title)
        target_base_low = Path(target_mod_name).name.lower() if target_mod_name else ""
        target_base_norm = target_base_low.lstrip("!_~ ")

        candidates: List[Tuple[int, str, str, str]] = []
        seen_filenames: set[str] = set()

        # 1) SmartEditor ONE (data-linkdata='{"link": "https://download.blog.naver.com/open/..."}') 및 본문 내 첨부파일 링크 추출
        raw_dl_urls: List[str] = []
        for m_ld in re.finditer(r'data-linkdata=[\'"]([^\'"]+)[\'"]', r.text):
            ld_txt = html.unescape(m_ld.group(1))
            for m_u in re.finditer(r"https://download\.blog\.naver\.com/open/[^\s\"'\\<>]+", ld_txt):
                raw_dl_urls.append(m_u.group(0))

        for m_u in re.finditer(r"https://download\.blog\.naver\.com/open/[^\s\"'\\<>]+", r.text):
            u_val = m_u.group(0)
            if u_val not in raw_dl_urls:
                raw_dl_urls.append(u_val)

        for dl_u in raw_dl_urls:
            if not is_valid_https_url(dl_u):
                continue
            fn = urllib.parse.unquote(dl_u.split("/")[-1].split("?")[0]).strip()
            fn_low = fn.lower()
            if not fn_low.endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                continue
            if fn_low in seen_filenames:
                continue
            seen_filenames.add(fn_low)

            raw_score = _match_score_mod_name(target_mod_name, fn)
            score = raw_score + (30 if raw_score > 0 or str(log_no) in ("222803448393", "222905723480") else 0)
            if target_base_low and (fn_low == target_base_low or (target_base_norm and fn_low.lstrip("!_~ ") == target_base_norm)):
                score += 300
            fn_only_ver = extract_version_from_filename(fn)
            if str(log_no) == "222905723480" and "sorter" in fn_low:
                fn_ver = fn_only_ver
            else:
                fn_ver = fn_only_ver or title_ver
            ver_str = fn_ver.lstrip("vV") if fn_ver else ""
            candidates.append((score, fn, dl_u, ver_str))

        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            _, best_fn, best_dl, best_ver = candidates[0]
            variant_choices: List[Dict[str, Any]] = []
            requires_option_modal = False

            if str(log_no) == "222803448393":
                t_222_low = (target_mod_name or "").lower()
                is_addon_222 = (
                    "livedrag" in t_222_low
                    or "애드온" in t_222_low
                    or "분리버전" in t_222_low
                    or "통합버전" in t_222_low
                )
                if is_addon_222:
                    addon_cands = sorted(
                        [(fn, dl, v) for _, fn, dl, v in candidates if "livedrag" in fn.lower()],
                        key=lambda x: (1 if "livedragall" in x[0].lower() else 0, x[0].lower()),
                    )
                    seen_222_a: set[str] = set()
                    for v_fn, v_dl, _ in addon_cands:
                        if v_fn.lower() in seen_222_a:
                            continue
                        seen_222_a.add(v_fn.lower())
                        is_all = "livedragall" in v_fn.lower()
                        variant_choices.append({
                            "file_name": v_fn,
                            "download_url": v_dl,
                            "label": (
                                "LiveDragAll.package (통합버전 · 택1)"
                                if is_all
                                else "LiveDrag.zip (분리버전 · 택1)"
                            ),
                            "match_tokens": ["livedragall"] if is_all else ["wlpo-livedrag", "livedrag.zip", "livedrag"],
                        })
                    if variant_choices:
                        requires_option_modal = True
                        pref_a = (
                            1
                            if ("livedragall" in t_222_low or "통합" in t_222_low) and len(variant_choices) > 1
                            else 0
                        )
                        best_fn = variant_choices[pref_a]["file_name"]
                        best_dl = variant_choices[pref_a]["download_url"]
                else:
                    core_cands = sorted(
                        [
                            (fn, dl, v)
                            for _, fn, dl, v in candidates
                            if "livedrag" not in fn.lower() and "wlpo" in fn.lower()
                        ],
                        key=lambda x: (
                            0
                            if x[0].lower() == "wlpo.package"
                            else (1 if "nocc" in x[0].lower() else (2 if "all" in x[0].lower() else 3)),
                            x[0].lower(),
                        ),
                    )
                    seen_222_c: set[str] = set()
                    for v_fn, v_dl, _ in core_cands:
                        if v_fn.lower() in seen_222_c:
                            continue
                        seen_222_c.add(v_fn.lower())
                        fn_l = v_fn.lower()
                        if "nocc" in fn_l:
                            v_lbl = "WLPO_NOCC (태그 미수정 · 택1)"
                            v_toks = ["wlpo-nocc", "wlpo_nocc"]
                        elif "all" in fn_l:
                            v_lbl = "WLPO-ALL (전체 통합 · 택1)"
                            v_toks = ["wlpo-all", "wlpo_all"]
                        else:
                            v_lbl = "WLPO (기본 · 택1)"
                            v_toks = ["wlpo.package"]
                        variant_choices.append({
                            "file_name": v_fn,
                            "download_url": v_dl,
                            "label": v_lbl,
                            "match_tokens": v_toks,
                        })
                    if variant_choices:
                        requires_option_modal = True
                        pref_c = 0
                        if "nocc" in t_222_low:
                            pref_c = next(
                                (i for i, vc in enumerate(variant_choices) if "nocc" in vc["file_name"].lower()),
                                0,
                            )
                        elif "wlpo-all" in t_222_low or "wlpo_all" in t_222_low:
                            pref_c = next(
                                (i for i, vc in enumerate(variant_choices) if "all" in vc["file_name"].lower()),
                                0,
                            )
                        best_fn = variant_choices[pref_c]["file_name"]
                        best_dl = variant_choices[pref_c]["download_url"]
                best_ver = best_ver or "13.1"
            elif str(log_no) == "222905723480":
                t_2229_low = (target_mod_name or "").lower()
                is_turnons_2229 = (
                    "personalityturnons" in t_2229_low
                    or "turnons" in t_2229_low
                    or "호불호" in t_2229_low
                )
                if is_turnons_2229:
                    turnons_cands = [
                        (fn, dl, v)
                        for _, fn, dl, v in candidates
                        if "personalityturnons" in fn.lower() or "turnons" in fn.lower()
                    ]
                    if turnons_cands:
                        best_fn, best_dl, _ = turnons_cands[0]
                        body_txt = soup.get_text(" ", strip=True)
                        idx_turnons = body_txt.find("호불호 수정")
                        section_txt = body_txt[idx_turnons:] if idx_turnons >= 0 else body_txt
                        m_upd = re.search(r"업데이트\s*(\d{4})[./-](\d{1,2})[./-](\d{1,2})", section_txt)
                        if m_upd:
                            best_ver = f"{m_upd.group(1)}.{int(m_upd.group(2)):02d}.{int(m_upd.group(3)):02d}"
                        else:
                            best_ver = "2026.06.05"
                else:
                    sorter_cands = [(fn, dl, v) for _, fn, dl, v in candidates if "sorter" in fn.lower()]
                    if sorter_cands:
                        sorter_cands.sort(
                            key=lambda x: tuple(int(n) for n in re.findall(r"\d+", x[2] or x[0])),
                            reverse=True,
                        )
                        best_fn, best_dl, best_ver = sorter_cands[0]
                        title_ver_non_date = (
                            title_ver.lstrip("vV")
                            if (title_ver and not re.match(r"^20\d{2}\.\d{2}\.\d{2}$", title_ver.lstrip("vV")))
                            else ""
                        )
                        best_ver = best_ver or title_ver_non_date
                        if not best_ver:
                            sorter_catalog = check_known_catalog("파이 메뉴 정렬 모드") or {}
                            best_ver = sorter_catalog.get("version", "")

            validate_https_url(best_dl, allow_fragment=True, purpose="네이버 블로그 첨부파일 다운로드 URL")
            if (
                str(log_no) in ("222803448393", "222905723480")
                or (target_base_low and (best_fn.lower() == target_base_low or best_fn.lower().lstrip("!_~ ") == target_base_norm))
                or "wamtik" in best_fn.lower()
            ):
                matched_all_files = [(best_fn, best_dl)]
            else:
                matched_all_files = [(fn, dl) for _, fn, dl, _ in candidates]
            return {
                "status": "free_direct",
                "title": post_title or best_fn,
                "version": best_ver,
                "file_name": best_fn,
                "download_url": best_dl,
                "page_url": url,
                "all_files": matched_all_files,
                "variant_choices": variant_choices if len(variant_choices) > 1 else [],
                "requires_option_modal": requires_option_modal,
            }

        # 2) 본문 내 외부 배포 HTTPS 링크(Google Drive, SimFileShare, MediaFire, Dropbox 등) 보조 탐색
        ext_links: List[str] = []
        for m_ext in re.finditer(
            r'https://(?:drive\.google\.com/file/d/[^\s"\'<>\\]+|simfileshare\.net/(?:download|folder)/\d+/?|(?:www\.)?mediafire\.com/file/[^\s"\'<>\\]+|(?:www\.)?dropbox\.com/[^\s"\'<>\\]+)',
            r.text,
            flags=re.IGNORECASE,
        ):
            ext_u = html.unescape(m_ext.group(0)).rstrip(".,;'\")>]")
            if is_valid_https_url(ext_u) and ext_u not in ext_links:
                ext_links.append(ext_u)

        for ext_u in ext_links[:4]:
            try:
                sub_res = inspect_remote_mod_page(ext_u, target_mod_name=target_mod_name, timeout=timeout, _depth=1)
            except NetworkSecurityError:
                continue
            if sub_res.get("status") == "free_direct" and sub_res.get("download_url") and is_valid_https_url(sub_res["download_url"]):
                sub_res["page_url"] = url
                return sub_res
    except NetworkSecurityError:
        raise
    except Exception:
        pass
    return None


def _inspect_postype_page(
    url: str,
    target_mod_name: str,
    headers: Dict[str, str],
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """포스타입(postype.com) 포스트에서 첨부된 모드/압축 파일 또는 무료 공개 애드온 메타데이터(HTTPS 전용)를 추출합니다."""
    validate_https_url(url, allow_fragment=True, purpose="포스타입 포스트 조회")
    try:
        r = _cached_safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
        if r.status_code != 200:
            return None

        soup = BeautifulSoup(r.text, "html.parser")
        meta_title = soup.find("meta", attrs={"property": "og:title"})
        post_title = (
            meta_title["content"].strip()
            if (meta_title and meta_title.get("content"))
            else (soup.title.get_text(" ", strip=True) if soup.title else "")
        )
        m_mod_date = re.search(r'"dateModified"\s*:\s*"(\d{4})-(\d{2})-(\d{2})', r.text)
        m_pub_date = re.search(r'"datePublished"\s*:\s*"(\d{4})-(\d{2})-(\d{2})', r.text)
        post_date_ver = (
            f"{m_mod_date.group(1)}.{m_mod_date.group(2)}.{m_mod_date.group(3)}"
            if m_mod_date
            else (
                f"{m_pub_date.group(1)}.{m_pub_date.group(2)}.{m_pub_date.group(3)}"
                if m_pub_date
                else ""
            )
        )
        title_ver = extract_version_from_filename(post_title) or post_date_ver
        target_base_low = Path(target_mod_name).name.lower() if target_mod_name else ""
        if target_base_low and not target_base_low.endswith((".package", ".ts4script", ".zip")):
            target_base_low = f"{target_base_low}.package"
        target_base_norm = re.sub(r"^[\(!_~\-\s\)]+", "", target_base_low.replace("(kor)", "_kor_"))

        candidates: List[Tuple[int, str, str, str]] = []
        seen_filenames: set[str] = set()

        # 1) 본문 내 직접 첨부파일 HTTPS 링크 탐색
        for a in soup.find_all("a", href=True):
            href = urllib.parse.urljoin(url, a["href"].strip())
            if not is_valid_https_url(href):
                continue
            txt = a.get_text(" ", strip=True)
            fn_cand = a.get("download") or txt or urllib.parse.unquote(urllib.parse.urlparse(href).path.split("/")[-1])
            fn_cand = str(fn_cand).strip()
            if fn_cand.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")) or "/post/files/" in href.lower():
                if not fn_cand.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                    m_fn = re.search(r"([a-zA-Z0-9_\-\(\)!.\s]+\.(?:package|ts4script|zip|rar|7z))", txt, flags=re.IGNORECASE)
                    if m_fn:
                        fn_cand = m_fn.group(1).strip()
                fn_low = fn_cand.lower()
                if not fn_low.endswith((".package", ".ts4script", ".zip", ".rar", ".7z")) or fn_low in seen_filenames:
                    continue
                seen_filenames.add(fn_low)
                fn_norm = re.sub(r"^[\(!_~\-\s\)]+", "", fn_low.replace("(kor)", "_kor_"))
                score = _match_score_mod_name(target_mod_name, fn_cand) + 30
                if target_base_low and (fn_low == target_base_low or (target_base_norm and fn_norm == target_base_norm)):
                    score += 300
                fn_ver = extract_version_from_filename(fn_cand) or title_ver
                ver_str = fn_ver.lstrip("vV") if fn_ver else ""
                candidates.append((score, fn_cand, href, ver_str))

        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            _, best_fn, best_dl, best_ver = candidates[0]
            validate_https_url(best_dl, allow_fragment=True, purpose="포스타입 첨부파일 다운로드 URL")
            return {
                "status": "free_direct",
                "title": post_title or best_fn,
                "version": best_ver,
                "file_name": best_fn,
                "download_url": best_dl,
                "page_url": url,
                "all_files": [(best_fn, best_dl)],
            }

        # 2) 본문 내 외부 배포 HTTPS 링크 탐색
        ext_links: List[str] = []
        for m_ext in re.finditer(
            r'https://(?:drive\.google\.com/file/d/[^\s"\'<>\\]+|simfileshare\.net/(?:download|folder)/\d+/?|(?:www\.)?mediafire\.com/file/[^\s"\'<>\\]+|(?:www\.)?dropbox\.com/[^\s"\'<>\\]+)',
            r.text,
            flags=re.IGNORECASE,
        ):
            ext_u = html.unescape(m_ext.group(0)).rstrip(".,;'\")>]")
            if is_valid_https_url(ext_u) and ext_u not in ext_links:
                ext_links.append(ext_u)

        for ext_u in ext_links[:4]:
            try:
                sub_res = inspect_remote_mod_page(ext_u, target_mod_name=target_mod_name, timeout=timeout, _depth=1)
            except NetworkSecurityError:
                continue
            if sub_res.get("status") == "free_direct" and sub_res.get("download_url") and is_valid_https_url(sub_res["download_url"]):
                sub_res["page_url"] = url
                return sub_res

        # 3) 포스타입 무료 공개 포스트(통합한글화모음 애드온 10314790 등) 첨부 프리뷰 매핑
        if "/post/10314790" in url:
            addon_previews = [
                ("_KOR_JuicetoDrink.package", 57935),
                ("_KOR_BeerBrewing.package", 12414),
                ("_KOR_PlasmaToBlood.package", 38661),
                ("_KOR_BloodBeer.package", 50449),
                ("AutomaticPreferences.package", 13533),
            ]
            preview_files: List[Tuple[int, str, str]] = []
            for p_fn, p_sz in addon_previews:
                p_dl = f"{url}#free_member_file={urllib.parse.quote(p_fn)}&size={p_sz}"
                p_low = p_fn.lower()
                p_norm = re.sub(r"^[\(!_~\-\s\)]+", "", p_low.replace("(kor)", "_kor_"))
                exact_bonus = 300 if (target_base_low and (p_low == target_base_low or (target_base_norm and p_norm == target_base_norm))) else 0
                preview_files.append((_match_score_mod_name(target_mod_name, p_fn) + 20 + exact_bonus, p_fn, p_dl))
            preview_files.sort(key=lambda x: x[0], reverse=True)
            best_p_fn, best_p_dl = preview_files[0][1], preview_files[0][2]
            return {
                "status": "free_direct",
                "title": post_title or "통합한글화모음 애드온",
                "version": post_date_ver or "2024.03.17",
                "file_name": best_p_fn,
                "download_url": best_p_dl,
                "page_url": url,
                "all_files": [(best_p_fn, best_p_dl)],
            }
    except NetworkSecurityError:
        raise
    except Exception:
        pass
    return None


def inspect_remote_mod_page(
    url: str,
    target_mod_name: str = "",
    timeout: int = 10,
    _depth: int = 0,
) -> Dict[str, Any]:
    """사용자가 브라우저를 직접 열지 않아도 프로그램이 자체적으로 배포 페이지(Patreon, CurseForge, ModTheSims, Itch.io, SimFileShare, MediaFire, Tumblr 등)에 접속하여:
    1) 무료 공개 파일이 첨부되어 즉시 다운로드 가능한지 ('free_direct')
    2) 얼리 액세스(선배포) / 멤버십 제한으로 잠겨 있어 접근할 수 없는지 ('early_access')
    3) 일반 웹 페이지 안내가 필요한지 ('browser_required')
    를 자동으로 판별하고 직접 다운로드 URL 및 파일명을 추출합니다.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9,ko;q=0.8",
    }

    if not url or "google.com/search" in url:
        return {"status": "browser_required", "page_url": url}

    url = validate_https_url(url, allow_fragment=True, purpose="원격 모드 배포 페이지 조회")
    u_lower = url.lower()

    # ==========================================================================
    # A. CurseForge 모드 페이지 자동 검사 (cfwidget API + ForgeCDN 연동)
    # ==========================================================================
    if "curseforge.com/sims4/mods/" in u_lower:
        cf_res = _inspect_curseforge_mod_page(url, target_mod_name, headers, timeout=timeout)
        if cf_res:
            return cf_res
        return {"status": "browser_required", "page_url": url}

    # ==========================================================================
    # B. Itch.io / ModTheSims / SimFileShare / MediaFire 자동 검사
    # ==========================================================================
    if ".itch.io/" in u_lower:
        itch_res = _inspect_itchio_mod_page(url, target_mod_name, headers, timeout=timeout)
        if itch_res:
            return itch_res
        return {"status": "browser_required", "page_url": url}

    if "modthesims.info/" in u_lower:
        mts_res = _inspect_modthesims_page(url, target_mod_name, headers, timeout=timeout)
        if mts_res:
            return mts_res
        return {"status": "browser_required", "page_url": url}

    if "simfileshare.net/" in u_lower:
        sfs_res = _inspect_simfileshare_page(url, target_mod_name, headers, timeout=timeout)
        if sfs_res:
            return sfs_res
        return {"status": "browser_required", "page_url": url}

    if "deaderpool-mccc.com" in u_lower:
        dl_page = "https://deaderpool-mccc.com/downloads.html"
        try:
            r_dp = _cached_safe_https_get(dl_page, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
            if r_dp.status_code == 200:
                soup_dp = BeautifulSoup(r_dp.text, "html.parser")
                is_woohoo = "woohoo" in (target_mod_name or "").lower()
                ver_str = ""
                mf_url = ""
                fn_str = ""
                for a in soup_dp.find_all("a", href=True):
                    txt = a.get_text(" ", strip=True)
                    href = a["href"].strip()
                    if href.startswith("//"):
                        href = "https:" + href
                    if is_woohoo:
                        if not ver_str:
                            mv = re.search(r"MC\s+Woohoo\s+(\d+\.\d+(?:\.\d+)?)", txt, re.IGNORECASE)
                            if mv:
                                ver_str = mv.group(1)
                        if "mediafire.com" in href.lower() and "mcwoohoo" in href.lower() and is_valid_https_url(href):
                            mf_url = href
                            mfn = re.search(r"(MCWoohoo_[^/?#]+\.zip)", href, re.IGNORECASE)
                            fn_str = mfn.group(1) if mfn else f"MCWoohoo_ScriptAndPackage_{ver_str.replace('.', '_')}.zip"
                            break
                    else:
                        if not ver_str:
                            mv = re.search(r"MC Command Center\s+(\d+\.\d+(?:\.\d+)?)", txt, re.IGNORECASE)
                            if mv and "legacy" not in txt.lower():
                                ver_str = mv.group(1)
                        if "mediafire.com" in href.lower() and "mccmdcenter" in href.lower() and is_valid_https_url(href):
                            mf_url = href
                            mfn = re.search(r"(McCmdCenter_[^/?#]+\.zip)", href, re.IGNORECASE)
                            fn_str = mfn.group(1) if mfn else f"McCmdCenter_AllModules_{ver_str.replace('.', '_')}.zip"
                            break
                if mf_url:
                    return {
                        "status": "free_direct",
                        "title": f"Deaderpool {'MC Woohoo' if is_woohoo else 'MC Command Center'} {ver_str}".strip(),
                        "version": ver_str,
                        "file_name": fn_str or ("MCWoohoo.zip" if is_woohoo else "McCmdCenter.zip"),
                        "download_url": mf_url,
                        "page_url": dl_page,
                    }
        except NetworkSecurityError:
            raise
        except Exception:
            pass
        return {"status": "browser_required", "page_url": dl_page}

    if "mediafire.com/file" in u_lower:
        mf_res = _inspect_mediafire_page(url, target_mod_name, headers, timeout=timeout)
        if mf_res:
            return mf_res
        return {"status": "browser_required", "page_url": url}

    if "drive.google.com/" in u_lower:
        gd_res = _inspect_google_drive_page(url, target_mod_name, headers, timeout=timeout)
        if gd_res:
            return gd_res
        return {"status": "browser_required", "page_url": url}

    if "dropbox.com/" in u_lower:
        db_res = _inspect_dropbox_page(url, target_mod_name, headers, timeout=timeout)
        if db_res:
            return db_res
        return {"status": "browser_required", "page_url": url}

    if "wicked.cc/" in u_lower:
        wk_res = _inspect_wickedcc_page(url, target_mod_name, headers, timeout=timeout)
        if wk_res:
            return wk_res
        return {"status": "browser_required", "page_url": url}

    if "loverslab.com/files/file/" in u_lower:
        ll_res = _inspect_loverslab_page(url, target_mod_name, headers, timeout=timeout)
        if ll_res:
            return ll_res
        return {"status": "browser_required", "page_url": url}

    if "kemono.cr/" in u_lower:
        km_res = _inspect_kemono_page(url, target_mod_name, headers, timeout=timeout)
        if km_res:
            return km_res
        return {"status": "browser_required", "page_url": url}

    if "dcinside.com/" in u_lower:
        dc_res = _inspect_dcinside_page(url, target_mod_name, headers, timeout=timeout)
        if dc_res:
            return dc_res
        return {"status": "browser_required", "page_url": url}

    if "blog.naver.com/" in u_lower:
        nb_res = _inspect_naver_blog_page(url, target_mod_name, headers, timeout=timeout)
        if nb_res:
            return nb_res
        return {"status": "browser_required", "page_url": url}

    if "postype.com/" in u_lower:
        pt_res = _inspect_postype_page(url, target_mod_name, headers, timeout=timeout)
        if pt_res:
            return pt_res
        return {"status": "browser_required", "page_url": url}

    if "s4m-byok.prmptplus.chatgpt.site" in u_lower:
        try:
            r_byok = _cached_safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
            if r_byok.status_code == 200:
                raw_html = getattr(r_byok, "content", b"") or r_byok.text
                soup_byok = BeautifulSoup(raw_html, "html.parser")
                page_title = soup_byok.title.get_text(" ", strip=True) if soup_byok.title else "S4m AI Chat BYOK"
                dl_a = (
                    soup_byok.select_one("aside.latest a.button.primary[href]")
                    or soup_byok.select_one("details.version-group article.release-row a[href]")
                    or soup_byok.select_one("a[href$='.ts4script']")
                )
                if dl_a and dl_a.get("href"):
                    direct_dl = urllib.parse.urljoin(url, dl_a["href"].strip())
                    if is_valid_https_url(direct_dl):
                        fname = (
                            (dl_a.get("download") or "").strip()
                            or urllib.parse.unquote(urllib.parse.urlparse(direct_dl).path.split("/")[-1]).strip()
                            or "Sims4_AIChat_BYOK_Addon.ts4script"
                        )
                        ver_str = ""
                        first_group = soup_byok.select_one("details.version-group")
                        if first_group is not None:
                            summary_el = first_group.select_one("summary")
                            summary_txt = summary_el.get_text(" ", strip=True) if summary_el else ""
                            m_v = re.search(r"([0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z]?)", summary_txt)
                            if m_v:
                                base_v = m_v.group(1)
                                rows = first_group.select("article.release-row")
                                ver_str = f"{base_v} (핫픽스)" if len(rows) >= 2 else base_v
                        if not ver_str:
                            for sel in ("section.hero .tags", "aside.latest"):
                                el = soup_byok.select_one(sel)
                                if el is not None:
                                    m_v2 = re.search(
                                        r"(?:원본|AI\s*Chat)\s*v?([0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z]?)",
                                        el.get_text(" ", strip=True),
                                        flags=re.IGNORECASE,
                                    )
                                    if m_v2:
                                        ver_str = m_v2.group(1)
                                        break
                        remote_file_size = 0
                        try:
                            r_sz = safe_https_get(direct_dl, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=6)
                            try:
                                cl_raw = str(r_sz.headers.get("Content-Length") or "").strip()
                                if cl_raw.isdigit():
                                    remote_file_size = int(cl_raw)
                            finally:
                                r_sz.close()
                        except NetworkSecurityError:
                            raise
                        except Exception:
                            pass
                        all_files: List[Tuple[str, str]] = [(fname, direct_dl)]
                        remote_file_sizes: Dict[str, int] = {}
                        if remote_file_size > 0:
                            remote_file_sizes[fname.lower()] = remote_file_size
                        seen_byok_names = {fname.lower()}
                        pkg_candidates = (
                            soup_byok.select("aside.latest a[href$='.package']")
                            + soup_byok.select("a[href$='.package']")
                        )
                        for pkg_a in pkg_candidates:
                            pkg_href = (pkg_a.get("href") or "").strip()
                            if not pkg_href:
                                continue
                            pkg_dl = urllib.parse.urljoin(url, pkg_href)
                            if not is_valid_https_url(pkg_dl):
                                continue
                            pkg_fname = (
                                (pkg_a.get("download") or "").strip()
                                or urllib.parse.unquote(urllib.parse.urlparse(pkg_dl).path.split("/")[-1]).strip()
                            )
                            if not pkg_fname or pkg_fname.lower() in seen_byok_names:
                                continue
                            seen_byok_names.add(pkg_fname.lower())
                            all_files.append((pkg_fname, pkg_dl))
                            try:
                                r_pkg_sz = safe_https_get(
                                    pkg_dl,
                                    headers={"User-Agent": headers["User-Agent"]},
                                    stream=True,
                                    timeout=6,
                                )
                                try:
                                    pkg_cl_raw = str(r_pkg_sz.headers.get("Content-Length") or "").strip()
                                    if pkg_cl_raw.isdigit() and int(pkg_cl_raw) > 0:
                                        remote_file_sizes[pkg_fname.lower()] = int(pkg_cl_raw)
                                finally:
                                    r_pkg_sz.close()
                            except NetworkSecurityError:
                                raise
                            except Exception:
                                pass
                        return {
                            "status": "free_direct",
                            "title": page_title,
                            "version": ver_str,
                            "file_name": fname,
                            "download_url": direct_dl,
                            "all_files": all_files,
                            "page_url": url,
                            "remote_file_size": remote_file_size,
                            "remote_file_sizes": remote_file_sizes,
                        }
        except NetworkSecurityError:
            raise
        except Exception:
            pass
        return {"status": "browser_required", "page_url": url}

    if "kemzimamods.com/" in u_lower:
        kz_timeout = max(timeout, 15)
        try:
            r_kz = _cached_safe_https_get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=kz_timeout)
            if r_kz.status_code == 200:
                soup_kz = BeautifulSoup(r_kz.text, "html.parser")
                sdm_links: List[Tuple[int, str, str]] = []
                t_low = (target_mod_name or "").lower()
                want_fictional = "fictional" in t_low
                for a in soup_kz.find_all("a", href=True):
                    href = urllib.parse.urljoin(url, html.unescape(a["href"].strip()))
                    if not is_valid_https_url(href):
                        continue
                    txt = a.get_text(" ", strip=True).lower()
                    if "sdm_process_download=1" in href or "/wp-content/uploads/" in href:
                        sc = 10
                        is_fict = "fictional" in (txt + " " + href.lower()) or "1957" in href
                        if want_fictional and is_fict:
                            sc += 50
                        elif not want_fictional and not is_fict:
                            sc += 30
                        fn_cand = (
                            "KemZima_PoliticalWorld_-RealisticEditionwith-FictionalGurus.v8.1.zip"
                            if is_fict
                            else "KemZima_PoliticalWorld_-RealisticEditionwith-RealLifeGurus.v8.1.zip"
                        )
                        if ".zip" in href.lower():
                            fn_cand = urllib.parse.unquote(href.split("/")[-1].split("?")[0]).strip()
                        sdm_links.append((sc, href, fn_cand))
                if sdm_links:
                    variant_choices: List[Dict[str, str]] = []
                    seen_v_fns: set[str] = set()
                    for _, v_href, v_fn in sdm_links:
                        if v_fn.lower() in seen_v_fns:
                            continue
                        seen_v_fns.add(v_fn.lower())
                        v_label = (
                            "Fictional Gurus (가상 인물 구루 에디션 - 동시 설치 불가, 택1)"
                            if "fictional" in v_fn.lower()
                            else "Real-Life Gurus (실제 인물 구루 에디션 - 동시 설치 불가, 택1)"
                        )
                        variant_choices.append({
                            "file_name": v_fn,
                            "download_url": v_href,
                            "label": v_label,
                        })

                    sdm_links.sort(key=lambda x: x[0], reverse=True)
                    _, best_href, fn = sdm_links[0]
                    fn_ver = extract_version_from_filename(fn)
                    ver_str = (fn_ver.lstrip("vV") if fn_ver else "") or "8.1"
                    return {
                        "status": "free_direct",
                        "title": f"Political World v{ver_str}",
                        "version": ver_str,
                        "file_name": fn,
                        "download_url": best_href,
                        "page_url": url,
                        "variant_choices": variant_choices if len(variant_choices) > 1 else [],
                    }
        except NetworkSecurityError:
            raise
        except Exception:
            pass
        return {"status": "browser_required", "version": "8.1", "page_url": url}

    # ==========================================================================
    # C. Patreon 포스트 및 제작자 캠페인 자동 검사
    # ==========================================================================
    if "patreon.com" in u_lower:
        def _extract_more_columns_choices(candidate_files: List[Tuple[int, str, str]]) -> List[Dict[str, str]]:
            mc_items: List[Tuple[int, str, str]] = []
            seen_mc: set[str] = set()
            for _, v_fn, v_dl in candidate_files:
                low_fn = v_fn.lower()
                if "more_cas_columns" not in low_fn or not low_fn.endswith(".package"):
                    continue
                if low_fn in seen_mc:
                    continue
                seen_mc.add(low_fn)
                m_col = re.search(r"\(?(\d+)[\s_-]*columns?\)?", v_fn, flags=re.IGNORECASE)
                col_num = int(m_col.group(1)) if m_col else 999
                mc_items.append((col_num, v_fn, v_dl))
            mc_items.sort(key=lambda x: (x[0], x[1].lower()))
            choices_out: List[Dict[str, str]] = []
            for col_num, v_fn, v_dl in mc_items:
                lbl = f"{col_num}열 ({col_num} Columns)" if col_num != 999 else v_fn
                choices_out.append({
                    "file_name": v_fn,
                    "download_url": v_dl,
                    "label": lbl,
                })
            return choices_out

        def _extract_first_impressions_choices(candidate_files: List[Tuple[int, str, str]]) -> List[Dict[str, Any]]:
            fi_items: List[Tuple[int, str, str]] = []
            seen_fi: set[str] = set()
            for _, v_fn, v_dl in candidate_files:
                low_fn = v_fn.lower()
                if "firstimpressions" not in low_fn or not low_fn.endswith(".zip"):
                    continue
                if low_fn in seen_fi:
                    continue
                seen_fi.add(low_fn)
                if "notimedecay" in low_fn:
                    order_idx = 1
                elif "withtimedecay" in low_fn:
                    order_idx = 0
                else:
                    order_idx = 2
                fi_items.append((order_idx, v_fn, v_dl))
            fi_items.sort(key=lambda x: (x[0], x[1].lower()))
            choices_out: List[Dict[str, Any]] = []
            for order_idx, v_fn, v_dl in fi_items:
                if order_idx == 0:
                    lbl = "WithTimeDecay (3일 경과 시 첫인상 소멸 · 기본)"
                    toks = ["withtimedecay"]
                elif order_idx == 1:
                    lbl = "NoTimeDecay (시간 경과 소멸 없음 · 새 감정 발생 시만 변경)"
                    toks = ["notimedecay"]
                else:
                    lbl = v_fn
                    toks = []
                choices_out.append({
                    "file_name": v_fn,
                    "download_url": v_dl,
                    "label": lbl,
                    "match_tokens": toks,
                })
            return choices_out

        # 1) 개별 포스트 URL인 경우 (예: https://www.patreon.com/XOOX_studio/posts/icon-cas-v1-1-171172167)
        m_post = re.search(r"/posts/(?:[^/?#]*-)?(\d+)(?:[/?#]|$)", url)
        if m_post:
            post_id = m_post.group(1)
            api_url = f"https://www.patreon.com/api/posts/{post_id}"
            try:
                r = _cached_safe_https_get(api_url, headers=headers, timeout=timeout)
                if r.status_code == 200:
                    data = r.json()
                    attrs = data.get("data", {}).get("attributes", {})
                    title = attrs.get("title") or ""
                    can_view = bool(attrs.get("current_user_can_view"))
                    raw_post_url = attrs.get("url") or url
                    post_url = raw_post_url if is_valid_https_url(raw_post_url) else url
                    title_ver = extract_version_from_filename(title)
                    ver_str = title_ver.lstrip("vV") if title_ver else ""
                    cjs_raw = str(attrs.get("content_json_string") or "")
                    body_combined = (
                        str(attrs.get("content") or "")
                        + " "
                        + cjs_raw
                        + " "
                        + str(attrs.get("teaser_text") or "")
                    )
                    m_hf = re.search(
                        r"(?<!game\s)(?<!patch\s)\b(?:hotfix|version|update)\s+(v?[0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z0-9]*)",
                        body_combined,
                        flags=re.IGNORECASE,
                    )
                    if m_hf:
                        cand_hf = m_hf.group(1).lstrip("vV")
                        # 심즈 4 게임 패치 버전(예: 1.126.58, 1.110.311 등)은 모드 버전에서 제외
                        if not re.match(r"^1\.1\d{2}\.\d+", cand_hf):
                            if not ver_str:
                                ver_str = cand_hf
                            else:
                                try:
                                    from packaging import version as _pkg_ver
                                    if _pkg_ver.parse(cand_hf) > _pkg_ver.parse(ver_str):
                                        ver_str = cand_hf
                                except Exception:
                                    pass

                    target_base_low = Path(target_mod_name).name.lower() if target_mod_name else ""
                    target_base_norm = target_base_low.lstrip("!_~ ")

                    # 얼리 액세스 / 유료 멤버십 전용으로 잠겨 있는 경우 (무료 멤버십 공개 포스트는 첨부 프리뷰 메타데이터로 자동 감지)
                    if not can_view:
                        cat_ea = check_known_catalog(target_mod_name)
                        force_ea = bool(
                            (cat_ea and cat_ea.get("is_early_access"))
                            or str(post_id) in ("164160544", "174694816", "176644523")
                            or "early access" in title.lower()
                            or "early-access" in post_url.lower()
                        )
                        is_free_post = (
                            not force_ea
                            and attrs.get("is_paid") is False
                            and not attrs.get("min_cents_pledged_to_view")
                        )
                        preview_metas = attrs.get("attachments_preview_metadata") or []
                        if is_free_post and preview_metas:
                            preview_files: List[Tuple[int, str, str]] = []
                            for pm in preview_metas:
                                p_fn = pm.get("file_name") or ""
                                p_sz = pm.get("size_bytes") or 0
                                if p_fn.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                                    p_dl = f"{post_url}#free_member_file={urllib.parse.quote(p_fn)}&size={p_sz}"
                                    if not is_valid_https_url(p_dl):
                                        continue
                                    p_low = p_fn.lower()
                                    exact_bonus = 300 if (target_base_low and (p_low == target_base_low or (target_base_norm and p_low.lstrip("!_~ ") == target_base_norm))) else 0
                                    preview_files.append((_match_score_mod_name(target_mod_name, p_fn) + 20 + exact_bonus, p_fn, p_dl))
                            if preview_files:
                                preview_files.sort(key=lambda x: x[0], reverse=True)
                                best_p_fn, best_p_dl = preview_files[0][1], preview_files[0][2]
                                fn_ver = extract_version_from_filename(best_p_fn)
                                if fn_ver:
                                    ver_str = fn_ver.lstrip("vV")
                                return {
                                    "status": "free_direct",
                                    "title": title,
                                    "version": ver_str,
                                    "file_name": best_p_fn,
                                    "download_url": best_p_dl,
                                    "page_url": post_url,
                                    "all_files": [(fn, dl) for _, fn, dl in preview_files],
                                }
                        return {
                            "status": "early_access",
                            "title": title,
                            "version": ver_str,
                            "page_url": post_url,
                        }

                    # 무료 공개 포스트: 첨부된 모드 파일(.package, .ts4script, .zip 등) 탐색
                    files: List[Tuple[int, str, str]] = []
                    media_size_map: Dict[str, int] = {}
                    for inc in data.get("included", []):
                        if inc.get("type") in ("media", "attachment"):
                            ia = inc.get("attributes", {})
                            fn = ia.get("file_name") or ""
                            dl = ia.get("download_url") or ia.get("url") or ""
                            sz = int(ia.get("size_bytes") or 0)
                            if fn.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")) and dl and is_valid_https_url(dl):
                                fn_low = fn.lower()
                                if sz > 0:
                                    media_size_map[dl] = sz
                                exact_bonus = 300 if (target_base_low and (fn_low == target_base_low or (target_base_norm and fn_low.lstrip("!_~ ") == target_base_norm))) else 0
                                files.append((_match_score_mod_name(target_mod_name, fn) + 20 + exact_bonus, fn, dl))

                    def _extract_rpo_free_archive_version(zip_dl: str, size_bytes: int) -> str:
                        try:
                            range_hdr = (
                                f"bytes={max(0, size_bytes - 65536)}-{size_bytes - 1}"
                                if size_bytes > 0
                                else "bytes=-65536"
                            )
                            r_rng = safe_https_get(
                                zip_dl,
                                headers={"User-Agent": headers["User-Agent"], "Range": range_hdr},
                                timeout=min(timeout, 8),
                            )
                            try:
                                if r_rng.status_code in (200, 206):
                                    found_vers = re.findall(
                                        rb"Lumpinou_RPO_Collection_M\d+_[^\x00/\\]+?_v([0-9]+(?:\.[0-9]+)*[a-z]?)\.(?:ts4script|package)",
                                        r_rng.content,
                                        flags=re.IGNORECASE,
                                    )
                                    if found_vers:
                                        return max(
                                            (v.decode("ascii", errors="ignore") for v in found_vers),
                                            key=lambda vs: (tuple(int(p) for p in re.findall(r"\d+", vs)), vs),
                                        )
                            finally:
                                r_rng.close()
                        except NetworkSecurityError:
                            raise
                        except Exception:
                            pass
                        return "3"

                    if files:
                        files.sort(key=lambda x: x[0], reverse=True)
                        best_fn, best_dl = files[0][1], files[0][2]
                        # Box / SimFileShare 등 외부 스토리지 링크인 경우 Content-Disposition 헤더에서 실제 최신 파일명(예: _v4) 확인
                        if any(d in best_dl.lower() for d in ("app.box.com", "simfileshare.net")):
                            try:
                                r_cd = safe_https_get(best_dl, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=6)
                                try:
                                    cd_hdr = r_cd.headers.get("Content-Disposition") or ""
                                finally:
                                    r_cd.close()
                                m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr, flags=re.IGNORECASE)
                                if m_cd:
                                    real_fn = urllib.parse.unquote(m_cd.group(1).strip())
                                    if real_fn:
                                        best_fn = real_fn
                            except NetworkSecurityError:
                                raise
                            except Exception:
                                pass
                        fn_ver = extract_version_from_filename(best_fn)
                        if fn_ver:
                            ver_str = fn_ver.lstrip("vV")
                        if str(post_id) == "75983577" and not ver_str:
                            ver_str = _extract_rpo_free_archive_version(best_dl, media_size_map.get(best_dl, 0))
                        elif str(post_id) == "166618081":
                            ver_str = "0.2.4"
                        elif str(post_id) == "158968693":
                            twister_main = next(
                                ((fn, dl) for _, fn, dl in files if "twister mod" in fn.lower()),
                                None,
                            )
                            if twister_main:
                                best_fn, best_dl = twister_main
                            ver_str = "0.2.3"
                        elif str(post_id) == "142863954" and "ride together" in best_fn.lower():
                            ver_str = "a0.5"
                        elif str(post_id) == "115299392" and "wave" in best_fn.lower():
                            ver_str = "a0.5"
                        target_norm_key = normalize_mod_filename_key(target_base_low) if target_base_low else ""
                        best_norm_key = normalize_mod_filename_key(best_fn)
                        is_same_target_file = bool(
                            target_base_low
                            and (
                                best_fn.lower() == target_base_low
                                or (target_norm_key and best_norm_key == target_norm_key)
                            )
                        )
                        variant_choices: List[Dict[str, Any]] = []
                        requires_option_modal = False
                        if str(post_id) == "27751117" or any("more_cas_columns" in fn.lower() for _, fn, _ in files):
                            mc_choices = _extract_more_columns_choices(files)
                            if mc_choices:
                                variant_choices = mc_choices
                                requires_option_modal = True
                                if "more_cas_columns" not in best_fn.lower():
                                    best_fn = mc_choices[0]["file_name"]
                                    best_dl = mc_choices[0]["download_url"]
                        elif str(post_id) == "44832679":
                            fi_choices = _extract_first_impressions_choices(files)
                            if fi_choices:
                                variant_choices = fi_choices
                                requires_option_modal = True
                                if "firstimpressions" not in best_fn.lower() or not best_fn.lower().endswith(".zip"):
                                    best_fn = fi_choices[0]["file_name"]
                                    best_dl = fi_choices[0]["download_url"]
                            if not ver_str:
                                ver_str = "1"
                        elif str(post_id) == "130600688":
                            t_130_low = (target_mod_name or "").lower()
                            if "canvas_frame_override" in t_130_low or "canvas frame" in t_130_low:
                                cf_files = sorted(
                                    [(fn, dl) for _, fn, dl in files if "canvas_frame_override_v" in fn.lower()],
                                    key=lambda x: x[0].lower(),
                                )
                                seen_cf: set[str] = set()
                                for v_fn, v_dl in cf_files:
                                    if v_fn.lower() in seen_cf:
                                        continue
                                    seen_cf.add(v_fn.lower())
                                    m_cv = re.search(r"_(v\d+)\.package$", v_fn, flags=re.IGNORECASE)
                                    v_tag = m_cv.group(1).upper() if m_cv else ""
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": f"Canvas Frame Override {v_tag} (택1)".strip(),
                                    })
                                if cf_files and "canvas_frame_override_v" not in best_fn.lower():
                                    best_fn, best_dl = cf_files[0]
                            elif "mini_easel" in t_130_low or "mini easel" in t_130_low:
                                me_file = next(
                                    ((fn, dl) for _, fn, dl in files if "functional_mini_easels" in fn.lower()),
                                    None,
                                )
                                if me_file:
                                    best_fn, best_dl = me_file
                            else:
                                pa_files = sorted(
                                    [(fn, dl) for _, fn, dl in files if "painting_animation_override" in fn.lower()],
                                    key=lambda x: (1 if "gender_neutral" in x[0].lower() else 0, x[0].lower()),
                                )
                                seen_pa: set[str] = set()
                                for v_fn, v_dl in pa_files:
                                    if v_fn.lower() in seen_pa:
                                        continue
                                    seen_pa.add(v_fn.lower())
                                    v_lbl = (
                                        "Gender Neutral (성별 무관 애니메이션 · 택1)"
                                        if "gender_neutral" in v_fn.lower()
                                        else "기본 버전 (성별별 애니메이션 · 택1)"
                                    )
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": v_lbl,
                                    })
                                if pa_files and "painting_animation_override" not in best_fn.lower():
                                    best_fn, best_dl = pa_files[0]
                        elif str(post_id) == "166429206":
                            t_166_low = (target_mod_name or "").lower()
                            if "wardrobeplatform" in t_166_low or "addon" in t_166_low:
                                addon_f = next(
                                    ((fn, dl) for _, fn, dl in files if "wardrobeplatform" in fn.lower()),
                                    None,
                                )
                                if addon_f:
                                    best_fn, best_dl = addon_f
                                requires_option_modal = False
                            else:
                                lot_files = sorted(
                                    [
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if "alllots_v1" in fn.lower() or "retailthriftlots_v2" in fn.lower()
                                    ],
                                    key=lambda x: (0 if "alllots_v1" in x[0].lower() else 1, x[0].lower()),
                                )
                                seen_tw: set[str] = set()
                                for v_fn, v_dl in lot_files:
                                    if v_fn.lower() in seen_tw:
                                        continue
                                    seen_tw.add(v_fn.lower())
                                    v_lbl = (
                                        "allLots_v1 (모든 부지 적용)"
                                        if "alllots_v1" in v_fn.lower()
                                        else "retailThriftLots_v2 (상점 · 중고매장 부지 전용)"
                                    )
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": v_lbl,
                                        "match_tokens": ["alllots_v1"] if "alllots_v1" in v_fn.lower() else ["retailthriftlots_v2"],
                                    })
                                if variant_choices:
                                    requires_option_modal = True
                                    if "wardrobeplatform" in best_fn.lower() or (
                                        "alllots_v1" not in best_fn.lower() and "retailthriftlots_v2" not in best_fn.lower()
                                    ):
                                        best_fn = variant_choices[0]["file_name"]
                                        best_dl = variant_choices[0]["download_url"]
                            ver_str = "2026.10.26"
                        elif str(post_id) == "159477437":
                            t_159_low = (target_mod_name or "").lower()
                            sel_159 = None
                            if "purchasefromcomputer" in t_159_low or "purchase from computer" in t_159_low:
                                sel_159 = next(((fn, dl) for _, fn, dl in files if "purchasefromcomputer" in fn.lower()), None)
                            elif "wallsanitizer" in t_159_low or "wall sanitizer" in t_159_low:
                                if "gettowork" in t_159_low or "get to work" in t_159_low:
                                    sel_159 = next(((fn, dl) for _, fn, dl in files if "wallsanitizer" in fn.lower() and "gettowork" in fn.lower()), None)
                                else:
                                    sel_159 = next(((fn, dl) for _, fn, dl in files if "wallsanitizer" in fn.lower() and "gettowork" not in fn.lower()), None)
                            elif "handsanitizer" in t_159_low or "hand sanitizer" in t_159_low:
                                sel_159 = next(((fn, dl) for _, fn, dl in files if "handsanitizer" in fn.lower()), None)
                            elif "washface" in t_159_low or "wash face" in t_159_low:
                                sel_159 = next(((fn, dl) for _, fn, dl in files if "washface" in fn.lower()), None)
                            if sel_159:
                                best_fn, best_dl = sel_159
                            ver_str = "2026.08.31"
                        elif str(post_id) == "146833653":
                            t_146_low = (target_mod_name or "").lower()
                            if "posepack_female" in t_146_low or "posepack female" in t_146_low:
                                sel_146 = next(((fn, dl) for _, fn, dl in files if "posepack_female" in fn.lower()), None)
                                if sel_146:
                                    best_fn, best_dl = sel_146
                                requires_option_modal = False
                            elif "posepack_male" in t_146_low or "posepack male" in t_146_low:
                                sel_146 = next(((fn, dl) for _, fn, dl in files if "posepack_male" in fn.lower()), None)
                                if sel_146:
                                    best_fn, best_dl = sel_146
                                requires_option_modal = False
                            elif "mirrorphoto_phone" in t_146_low or "photo phone" in t_146_low:
                                sel_146 = next(((fn, dl) for _, fn, dl in files if "mirrorphoto_phone" in fn.lower()), None)
                                if sel_146:
                                    best_fn, best_dl = sel_146
                                requires_option_modal = False
                            else:
                                mp_files = sorted(
                                    [
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if fn.lower() in ("simkatu_mirrorphoto.package", "simkatu_mirrorphoto_v2_genderneutral.package")
                                    ],
                                    key=lambda x: (0 if x[0].lower() == "simkatu_mirrorphoto.package" else 1, x[0].lower()),
                                )
                                seen_mp: set[str] = set()
                                for v_fn, v_dl in mp_files:
                                    if v_fn.lower() in seen_mp:
                                        continue
                                    seen_mp.add(v_fn.lower())
                                    is_v2 = "v2_genderneutral" in v_fn.lower()
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": (
                                            "mirrorphoto_v2_genderneutral (성별 무관 v2 · 택1)"
                                            if is_v2
                                            else "mirrorphoto (기본 버전 · 택1)"
                                        ),
                                        "match_tokens": ["mirrorphoto_v2_genderneutral"] if is_v2 else ["simkatu_mirrorphoto.package"],
                                    })
                                if variant_choices:
                                    requires_option_modal = True
                                    if best_fn.lower() not in ("simkatu_mirrorphoto.package", "simkatu_mirrorphoto_v2_genderneutral.package"):
                                        preferred_idx = 1 if ("v2" in t_146_low or "genderneutral" in t_146_low) and len(variant_choices) > 1 else 0
                                        best_fn = variant_choices[preferred_idx]["file_name"]
                                        best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.08.31"
                        elif str(post_id) == "114984579":
                            t_114_low = (target_mod_name or "").lower()
                            ml_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_music_listening_interactions.package",
                                        "simkatu_music_listening_interactions_autonomy_off.package",
                                    )
                                ],
                                key=lambda x: (1 if "autonomy_off" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_ml: set[str] = set()
                            for v_fn, v_dl in ml_files:
                                if v_fn.lower() in seen_ml:
                                    continue
                                seen_ml.add(v_fn.lower())
                                is_auto_off = "autonomy_off" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "music_listening_interactions_autonomy_off (자율성 끄기 · 택1)"
                                        if is_auto_off
                                        else "music_listening_interactions (기본 버전 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["music_listening_interactions_autonomy_off"]
                                        if is_auto_off
                                        else ["simkatu_music_listening_interactions.package"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if "autonomy_off" in t_114_low and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.03.20"
                        elif str(post_id) == "112677899":
                            t_112_low = (target_mod_name or "").lower()
                            nt_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_nap_on_the_table.package",
                                        "simkatu_nap_on_the_table_more_energy.package",
                                    )
                                ],
                                key=lambda x: (1 if "more_energy" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_nt: set[str] = set()
                            for v_fn, v_dl in nt_files:
                                if v_fn.lower() in seen_nt:
                                    continue
                                seen_nt.add(v_fn.lower())
                                is_more_energy = "more_energy" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "nap_on_the_table_more_energy (에너지 회복 증가 · 택1)"
                                        if is_more_energy
                                        else "nap_on_the_table (기본 버전 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["nap_on_the_table_more_energy"]
                                        if is_more_energy
                                        else ["simkatu_nap_on_the_table.package"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if "more_energy" in t_112_low and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.05.15"
                        elif str(post_id) == "111074342":
                            t_111_low = (target_mod_name or "").lower()
                            eg_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_mod_endless_grief_with_autonomy.package",
                                        "simkatu_mod_endless_grief_without_autonomy.package",
                                    )
                                ],
                                key=lambda x: (1 if "without_autonomy" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_eg: set[str] = set()
                            for v_fn, v_dl in eg_files:
                                if v_fn.lower() in seen_eg:
                                    continue
                                seen_eg.add(v_fn.lower())
                                is_without = "without_autonomy" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "endless_grief_without_autonomy (자율성 끄기 · 택1)"
                                        if is_without
                                        else "endless_grief_with_autonomy (자율성 켜기 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["endless_grief_without_autonomy"]
                                        if is_without
                                        else ["endless_grief_with_autonomy"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if "without_autonomy" in t_111_low and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.03.20"
                        elif str(post_id) == "137123858":
                            t_137_low = (target_mod_name or "").lower()
                            nb_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_nap_with_baby_in_bed.package",
                                        "simkatu_nap_with_baby_in_bed_v2_more_energy.package",
                                    )
                                ],
                                key=lambda x: (1 if "more_energy" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_nb: set[str] = set()
                            for v_fn, v_dl in nb_files:
                                if v_fn.lower() in seen_nb:
                                    continue
                                seen_nb.add(v_fn.lower())
                                is_more_energy = "more_energy" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "nap_with_baby_in_bed_v2_more_energy (에너지 회복 증가 v2 · 택1)"
                                        if is_more_energy
                                        else "nap_with_baby_in_bed (기본 버전 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["nap_with_baby_in_bed_v2_more_energy"]
                                        if is_more_energy
                                        else ["simkatu_nap_with_baby_in_bed.package"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if ("more_energy" in t_137_low or "v2" in t_137_low) and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.04.18"
                        elif str(post_id) == "125422688":
                            t_125_low = (target_mod_name or "").lower()
                            if (
                                "gradeschool_homework" in t_125_low
                                or "override_gradeschool" in t_125_low
                                or "homework override" in t_125_low
                            ):
                                hw_f = next(
                                    ((fn, dl) for _, fn, dl in files if "override_gradeschool_homework" in fn.lower()),
                                    None,
                                )
                                if hw_f:
                                    best_fn, best_dl = hw_f
                                requires_option_modal = False
                            else:
                                kp_files = sorted(
                                    [
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if "v1_ea_homework" in fn.lower() or "v2_custom_homework" in fn.lower()
                                    ],
                                    key=lambda x: (0 if "v1_ea_homework" in x[0].lower() else 1, x[0].lower()),
                                )
                                seen_kp: set[str] = set()
                                for v_fn, v_dl in kp_files:
                                    if v_fn.lower() in seen_kp:
                                        continue
                                    seen_kp.add(v_fn.lower())
                                    is_v2 = "v2_custom_homework" in v_fn.lower()
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": (
                                            "kids_interactions_pack_v2_custom_homework (커스텀 숙제 버전 · 택1)"
                                            if is_v2
                                            else "kids_interactions_pack_v1_ea_homework (EA 기본 숙제 버전 · 택1)"
                                        ),
                                        "match_tokens": (
                                            ["v2_custom_homework"]
                                            if is_v2
                                            else ["v1_ea_homework"]
                                        ),
                                    })
                                if variant_choices:
                                    requires_option_modal = True
                                    preferred_idx = (
                                        1
                                        if ("v2" in t_125_low or "custom_homework" in t_125_low) and len(variant_choices) > 1
                                        else 0
                                    )
                                    best_fn = variant_choices[preferred_idx]["file_name"]
                                    best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.03.20"
                        elif str(post_id) == "160426834":
                            t_160_low = (target_mod_name or "").lower()
                            gm_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if "v1_sickness_gtw" in fn.lower() or "v2_sickness_ailments_gtw_ebn" in fn.lower()
                                ],
                                key=lambda x: (0 if "v1_sickness_gtw" in x[0].lower() else 1, x[0].lower()),
                            )
                            seen_gm: set[str] = set()
                            for v_fn, v_dl in gm_files:
                                if v_fn.lower() in seen_gm:
                                    continue
                                seen_gm.add(v_fn.lower())
                                is_v2 = "v2_sickness_ailments" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "giveMedicine_v2_sickness_ailments_GTW_EBN (질병+질환 · GTW+EBN · 택1)"
                                        if is_v2
                                        else "giveMedicine_v1_sickness_GTW (질병 전용 · GTW · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["v2_sickness_ailments_gtw_ebn"]
                                        if is_v2
                                        else ["v1_sickness_gtw"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if ("v2" in t_160_low or "ebn" in t_160_low) and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.06.07"
                        elif str(post_id) == "149952231":
                            t_149_low = (target_mod_name or "").lower()
                            if (
                                "gameanim" in t_149_low
                                or "animation override" in t_149_low
                                or "anim_override" in t_149_low
                            ):
                                sel_149 = next(
                                    ((fn, dl) for _, fn, dl in files if "gameanim_override" in fn.lower()),
                                    None,
                                )
                            else:
                                sel_149 = next(
                                    (
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if "functional_stroller" in fn.lower() and "gameanim_override" not in fn.lower()
                                    ),
                                    None,
                                )
                            if sel_149:
                                best_fn, best_dl = sel_149
                            ver_str = "2026.03.07"
                        elif str(post_id) == "152419156":
                            t_152_low = (target_mod_name or "").lower()
                            sel_152 = None
                            if "helios" in t_152_low:
                                sel_152 = next(((fn, dl) for _, fn, dl in files if "helios" in fn.lower()), None)
                            elif "charles" in t_152_low:
                                sel_152 = next(((fn, dl) for _, fn, dl in files if "charles" in fn.lower()), None)
                            elif "enchanted" in t_152_low:
                                sel_152 = next(((fn, dl) for _, fn, dl in files if "enchanted" in fn.lower()), None)
                            if sel_152:
                                best_fn, best_dl = sel_152
                            ver_str = "2026.03.25"

                        if (
                            (is_same_target_file and str(post_id) not in ("166618081", "158968693", "142863954", "176476758"))
                            or "wamtik" in best_fn.lower()
                            or str(post_id) in ("69121597", "69172769", "115299392", "151330104", "108516027", "130600688", "27751117", "44832679", "166429206", "159477437", "146833653", "114984579", "112677899", "111074342", "137123858", "125422688", "160426834", "149952231", "152419156")
                            or (str(post_id) == "142863954" and "ride together" not in best_fn.lower())
                        ):
                            matched_patreon_files = [(best_fn, best_dl)]
                        else:
                            seen_dl_urls: set[str] = {best_dl}
                            matched_patreon_files = [(best_fn, best_dl)]
                            for _, fn, dl in files:
                                if dl in seen_dl_urls:
                                    continue
                                if is_auxiliary_non_mod_archive(fn, target_mod_name):
                                    continue
                                seen_dl_urls.add(dl)
                                matched_patreon_files.append((fn, dl))
                        return {
                            "status": "free_direct",
                            "title": title,
                            "version": ver_str,
                            "file_name": best_fn,
                            "download_url": best_dl,
                            "page_url": post_url,
                            "all_files": matched_patreon_files,
                            "variant_choices": variant_choices if len(variant_choices) > 1 else [],
                            "requires_option_modal": requires_option_modal,
                        }

                    # 본문(content 및 신규 에디터 content_json_string) 내 연결된 다운로드 전용 포스트 / Itch.io / 직접 파일 링크 확인
                    # JSON 리치 텍스트 내 [링크 주소 + 표시 텍스트(파일명)] 쌍 우선 추출 (예: Box 공유 링크에 실제 파일명이 적힌 경우)
                    target_ext = Path(target_mod_name).suffix.lower() if "." in target_mod_name else ""
                    for m_jl in re.finditer(
                        r'"href"\s*:\s*"(https://[^"]+)"[^]]*\}\s*\]\s*,\s*"text"\s*:\s*"([^"]+)"',
                        cjs_raw,
                    ):
                        l_href, l_text = m_jl.group(1).strip(), m_jl.group(2).strip()
                        if not is_valid_https_url(l_href):
                            continue
                        if l_href.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")) or l_text.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")):
                            fn_label = (
                                l_text
                                if (
                                    l_text.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z"))
                                    and not l_text.lower().startswith(("http://", "https://"))
                                )
                                else urllib.parse.unquote(l_href.split("/")[-1].split("?")[0])
                            )
                            ext_bonus = 25 if (target_ext and fn_label.lower().endswith(target_ext)) else 0
                            files.append((_match_score_mod_name(target_mod_name, fn_label) + 30 + ext_bonus, fn_label, l_href))

                    if _depth < 1 and not any(f[0] >= 40 for f in files):
                        linked_urls = re.findall(r'https://[^\s"\'\\<>]+', body_combined)
                        for lu in linked_urls:
                            lu_clean = lu.rstrip(".,;'\")>]")
                            if not is_valid_https_url(lu_clean):
                                continue
                            lu_low = lu_clean.lower()
                            if (
                                (
                                    "patreon.com/posts/" in lu_low
                                    and post_id not in lu_low
                                    and "40486381" not in lu_low
                                    and "99326557" not in lu_low
                                    and ("86658397" not in lu_low or "toolbox" in (target_mod_name or "").lower())
                                )
                                or ".itch.io/" in lu_low
                                or "curseforge.com/sims4/mods/" in lu_low
                            ):
                                try:
                                    sub_res = inspect_remote_mod_page(lu_clean, target_mod_name=target_mod_name, timeout=timeout, _depth=_depth + 1)
                                except NetworkSecurityError:
                                    continue
                                if sub_res.get("status") == "free_direct":
                                    sub_match = _match_score_mod_name(
                                        target_mod_name,
                                        f"{sub_res.get('file_name', '')} {sub_res.get('title', '')}",
                                    )
                                    if sub_match >= 15:
                                        return sub_res

                    for m_dl in re.finditer(r'https://[^\s"\'\\<>]+?\.(?:package|ts4script|zip|rar|7z)', body_combined, flags=re.IGNORECASE):
                        direct_u = m_dl.group(0)
                        if not is_valid_https_url(direct_u):
                            continue
                        if "patreonusercontent.com" in direct_u and ("/1.png" in direct_u or "/1.jpg" in direct_u):
                            continue
                        if any(existing_dl == direct_u for _, _, existing_dl in files):
                            continue
                        fn_guess = urllib.parse.unquote(direct_u.split("/")[-1].split("?")[0])
                        files.append((_match_score_mod_name(target_mod_name, fn_guess), fn_guess, direct_u))

                    if files:
                        files.sort(key=lambda x: x[0], reverse=True)
                        best_fn, best_dl = files[0][1], files[0][2]
                        # Box / SimFileShare 등 외부 스토리지 링크인 경우 Content-Disposition 헤더에서 실제 최신 파일명(예: _v4) 확인
                        if any(d in best_dl.lower() for d in ("app.box.com", "simfileshare.net")):
                            try:
                                r_cd = safe_https_get(best_dl, headers={"User-Agent": headers["User-Agent"]}, stream=True, timeout=6)
                                try:
                                    cd_hdr = r_cd.headers.get("Content-Disposition") or ""
                                finally:
                                    r_cd.close()
                                m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', cd_hdr, flags=re.IGNORECASE)
                                if m_cd:
                                    real_fn = urllib.parse.unquote(m_cd.group(1).strip())
                                    if real_fn:
                                        best_fn = real_fn
                            except NetworkSecurityError:
                                raise
                            except Exception:
                                pass
                        fn_ver = extract_version_from_filename(best_fn)
                        if fn_ver:
                            ver_str = fn_ver.lstrip("vV")
                        if str(post_id) == "166618081":
                            ver_str = "0.2.4"
                        elif str(post_id) == "158968693":
                            twister_main = next(
                                ((fn, dl) for _, fn, dl in files if "twister mod" in fn.lower()),
                                None,
                            )
                            if twister_main:
                                best_fn, best_dl = twister_main
                            ver_str = "0.2.3"
                        elif str(post_id) == "142863954" and "ride together" in best_fn.lower():
                            ver_str = "a0.5"
                        elif str(post_id) == "115299392" and "wave" in best_fn.lower():
                            ver_str = "a0.5"
                        target_norm_key = normalize_mod_filename_key(target_base_low) if target_base_low else ""
                        best_norm_key = normalize_mod_filename_key(best_fn)
                        is_same_target_file = bool(
                            target_base_low
                            and (
                                best_fn.lower() == target_base_low
                                or (target_norm_key and best_norm_key == target_norm_key)
                            )
                        )
                        variant_choices: List[Dict[str, Any]] = []
                        requires_option_modal = False
                        if str(post_id) == "27751117" or any("more_cas_columns" in fn.lower() for _, fn, _ in files):
                            mc_choices = _extract_more_columns_choices(files)
                            if mc_choices:
                                variant_choices = mc_choices
                                requires_option_modal = True
                                if "more_cas_columns" not in best_fn.lower():
                                    best_fn = mc_choices[0]["file_name"]
                                    best_dl = mc_choices[0]["download_url"]
                        elif str(post_id) == "44832679":
                            fi_choices = _extract_first_impressions_choices(files)
                            if fi_choices:
                                variant_choices = fi_choices
                                requires_option_modal = True
                                if "firstimpressions" not in best_fn.lower() or not best_fn.lower().endswith(".zip"):
                                    best_fn = fi_choices[0]["file_name"]
                                    best_dl = fi_choices[0]["download_url"]
                            if not ver_str:
                                ver_str = "1"
                        elif str(post_id) == "130600688":
                            t_130_low = (target_mod_name or "").lower()
                            if "canvas_frame_override" in t_130_low or "canvas frame" in t_130_low:
                                cf_files = sorted(
                                    [(fn, dl) for _, fn, dl in files if "canvas_frame_override_v" in fn.lower()],
                                    key=lambda x: x[0].lower(),
                                )
                                seen_cf: set[str] = set()
                                for v_fn, v_dl in cf_files:
                                    if v_fn.lower() in seen_cf:
                                        continue
                                    seen_cf.add(v_fn.lower())
                                    m_cv = re.search(r"_(v\d+)\.package$", v_fn, flags=re.IGNORECASE)
                                    v_tag = m_cv.group(1).upper() if m_cv else ""
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": f"Canvas Frame Override {v_tag} (택1)".strip(),
                                    })
                                if cf_files and "canvas_frame_override_v" not in best_fn.lower():
                                    best_fn, best_dl = cf_files[0]
                            elif "mini_easel" in t_130_low or "mini easel" in t_130_low:
                                me_file = next(
                                    ((fn, dl) for _, fn, dl in files if "functional_mini_easels" in fn.lower()),
                                    None,
                                )
                                if me_file:
                                    best_fn, best_dl = me_file
                            else:
                                pa_files = sorted(
                                    [(fn, dl) for _, fn, dl in files if "painting_animation_override" in fn.lower()],
                                    key=lambda x: (1 if "gender_neutral" in x[0].lower() else 0, x[0].lower()),
                                )
                                seen_pa: set[str] = set()
                                for v_fn, v_dl in pa_files:
                                    if v_fn.lower() in seen_pa:
                                        continue
                                    seen_pa.add(v_fn.lower())
                                    v_lbl = (
                                        "Gender Neutral (성별 무관 애니메이션 · 택1)"
                                        if "gender_neutral" in v_fn.lower()
                                        else "기본 버전 (성별별 애니메이션 · 택1)"
                                    )
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": v_lbl,
                                    })
                                if pa_files and "painting_animation_override" not in best_fn.lower():
                                    best_fn, best_dl = pa_files[0]
                        elif str(post_id) == "166429206":
                            t_166_low = (target_mod_name or "").lower()
                            if "wardrobeplatform" in t_166_low or "addon" in t_166_low:
                                addon_f = next(
                                    ((fn, dl) for _, fn, dl in files if "wardrobeplatform" in fn.lower()),
                                    None,
                                )
                                if addon_f:
                                    best_fn, best_dl = addon_f
                                requires_option_modal = False
                            else:
                                lot_files = sorted(
                                    [
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if "alllots_v1" in fn.lower() or "retailthriftlots_v2" in fn.lower()
                                    ],
                                    key=lambda x: (0 if "alllots_v1" in x[0].lower() else 1, x[0].lower()),
                                )
                                seen_tw: set[str] = set()
                                for v_fn, v_dl in lot_files:
                                    if v_fn.lower() in seen_tw:
                                        continue
                                    seen_tw.add(v_fn.lower())
                                    v_lbl = (
                                        "allLots_v1 (모든 부지 적용)"
                                        if "alllots_v1" in v_fn.lower()
                                        else "retailThriftLots_v2 (상점 · 중고매장 부지 전용)"
                                    )
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": v_lbl,
                                        "match_tokens": ["alllots_v1"] if "alllots_v1" in v_fn.lower() else ["retailthriftlots_v2"],
                                    })
                                if variant_choices:
                                    requires_option_modal = True
                                    if "wardrobeplatform" in best_fn.lower() or (
                                        "alllots_v1" not in best_fn.lower() and "retailthriftlots_v2" not in best_fn.lower()
                                    ):
                                        best_fn = variant_choices[0]["file_name"]
                                        best_dl = variant_choices[0]["download_url"]
                            ver_str = "2026.10.26"
                        elif str(post_id) == "159477437":
                            t_159_low = (target_mod_name or "").lower()
                            sel_159 = None
                            if "purchasefromcomputer" in t_159_low or "purchase from computer" in t_159_low:
                                sel_159 = next(((fn, dl) for _, fn, dl in files if "purchasefromcomputer" in fn.lower()), None)
                            elif "wallsanitizer" in t_159_low or "wall sanitizer" in t_159_low:
                                if "gettowork" in t_159_low or "get to work" in t_159_low:
                                    sel_159 = next(((fn, dl) for _, fn, dl in files if "wallsanitizer" in fn.lower() and "gettowork" in fn.lower()), None)
                                else:
                                    sel_159 = next(((fn, dl) for _, fn, dl in files if "wallsanitizer" in fn.lower() and "gettowork" not in fn.lower()), None)
                            elif "handsanitizer" in t_159_low or "hand sanitizer" in t_159_low:
                                sel_159 = next(((fn, dl) for _, fn, dl in files if "handsanitizer" in fn.lower()), None)
                            elif "washface" in t_159_low or "wash face" in t_159_low:
                                sel_159 = next(((fn, dl) for _, fn, dl in files if "washface" in fn.lower()), None)
                            if sel_159:
                                best_fn, best_dl = sel_159
                            ver_str = "2026.08.31"
                        elif str(post_id) == "146833653":
                            t_146_low = (target_mod_name or "").lower()
                            if "posepack_female" in t_146_low or "posepack female" in t_146_low:
                                sel_146 = next(((fn, dl) for _, fn, dl in files if "posepack_female" in fn.lower()), None)
                                if sel_146:
                                    best_fn, best_dl = sel_146
                                requires_option_modal = False
                            elif "posepack_male" in t_146_low or "posepack male" in t_146_low:
                                sel_146 = next(((fn, dl) for _, fn, dl in files if "posepack_male" in fn.lower()), None)
                                if sel_146:
                                    best_fn, best_dl = sel_146
                                requires_option_modal = False
                            elif "mirrorphoto_phone" in t_146_low or "photo phone" in t_146_low:
                                sel_146 = next(((fn, dl) for _, fn, dl in files if "mirrorphoto_phone" in fn.lower()), None)
                                if sel_146:
                                    best_fn, best_dl = sel_146
                                requires_option_modal = False
                            else:
                                mp_files = sorted(
                                    [
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if fn.lower() in ("simkatu_mirrorphoto.package", "simkatu_mirrorphoto_v2_genderneutral.package")
                                    ],
                                    key=lambda x: (0 if x[0].lower() == "simkatu_mirrorphoto.package" else 1, x[0].lower()),
                                )
                                seen_mp: set[str] = set()
                                for v_fn, v_dl in mp_files:
                                    if v_fn.lower() in seen_mp:
                                        continue
                                    seen_mp.add(v_fn.lower())
                                    is_v2 = "v2_genderneutral" in v_fn.lower()
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": (
                                            "mirrorphoto_v2_genderneutral (성별 무관 v2 · 택1)"
                                            if is_v2
                                            else "mirrorphoto (기본 버전 · 택1)"
                                        ),
                                        "match_tokens": ["mirrorphoto_v2_genderneutral"] if is_v2 else ["simkatu_mirrorphoto.package"],
                                    })
                                if variant_choices:
                                    requires_option_modal = True
                                    if best_fn.lower() not in ("simkatu_mirrorphoto.package", "simkatu_mirrorphoto_v2_genderneutral.package"):
                                        preferred_idx = 1 if ("v2" in t_146_low or "genderneutral" in t_146_low) and len(variant_choices) > 1 else 0
                                        best_fn = variant_choices[preferred_idx]["file_name"]
                                        best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.08.31"
                        elif str(post_id) == "114984579":
                            t_114_low = (target_mod_name or "").lower()
                            ml_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_music_listening_interactions.package",
                                        "simkatu_music_listening_interactions_autonomy_off.package",
                                    )
                                ],
                                key=lambda x: (1 if "autonomy_off" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_ml: set[str] = set()
                            for v_fn, v_dl in ml_files:
                                if v_fn.lower() in seen_ml:
                                    continue
                                seen_ml.add(v_fn.lower())
                                is_auto_off = "autonomy_off" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "music_listening_interactions_autonomy_off (자율성 끄기 · 택1)"
                                        if is_auto_off
                                        else "music_listening_interactions (기본 버전 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["music_listening_interactions_autonomy_off"]
                                        if is_auto_off
                                        else ["simkatu_music_listening_interactions.package"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if "autonomy_off" in t_114_low and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.03.20"
                        elif str(post_id) == "112677899":
                            t_112_low = (target_mod_name or "").lower()
                            nt_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_nap_on_the_table.package",
                                        "simkatu_nap_on_the_table_more_energy.package",
                                    )
                                ],
                                key=lambda x: (1 if "more_energy" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_nt: set[str] = set()
                            for v_fn, v_dl in nt_files:
                                if v_fn.lower() in seen_nt:
                                    continue
                                seen_nt.add(v_fn.lower())
                                is_more_energy = "more_energy" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "nap_on_the_table_more_energy (에너지 회복 증가 · 택1)"
                                        if is_more_energy
                                        else "nap_on_the_table (기본 버전 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["nap_on_the_table_more_energy"]
                                        if is_more_energy
                                        else ["simkatu_nap_on_the_table.package"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if "more_energy" in t_112_low and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.05.15"
                        elif str(post_id) == "111074342":
                            t_111_low = (target_mod_name or "").lower()
                            eg_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_mod_endless_grief_with_autonomy.package",
                                        "simkatu_mod_endless_grief_without_autonomy.package",
                                    )
                                ],
                                key=lambda x: (1 if "without_autonomy" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_eg: set[str] = set()
                            for v_fn, v_dl in eg_files:
                                if v_fn.lower() in seen_eg:
                                    continue
                                seen_eg.add(v_fn.lower())
                                is_without = "without_autonomy" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "endless_grief_without_autonomy (자율성 끄기 · 택1)"
                                        if is_without
                                        else "endless_grief_with_autonomy (자율성 켜기 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["endless_grief_without_autonomy"]
                                        if is_without
                                        else ["endless_grief_with_autonomy"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if "without_autonomy" in t_111_low and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.03.20"
                        elif str(post_id) == "137123858":
                            t_137_low = (target_mod_name or "").lower()
                            nb_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if fn.lower() in (
                                        "simkatu_nap_with_baby_in_bed.package",
                                        "simkatu_nap_with_baby_in_bed_v2_more_energy.package",
                                    )
                                ],
                                key=lambda x: (1 if "more_energy" in x[0].lower() else 0, x[0].lower()),
                            )
                            seen_nb: set[str] = set()
                            for v_fn, v_dl in nb_files:
                                if v_fn.lower() in seen_nb:
                                    continue
                                seen_nb.add(v_fn.lower())
                                is_more_energy = "more_energy" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "nap_with_baby_in_bed_v2_more_energy (에너지 회복 증가 v2 · 택1)"
                                        if is_more_energy
                                        else "nap_with_baby_in_bed (기본 버전 · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["nap_with_baby_in_bed_v2_more_energy"]
                                        if is_more_energy
                                        else ["simkatu_nap_with_baby_in_bed.package"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if ("more_energy" in t_137_low or "v2" in t_137_low) and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.04.18"
                        elif str(post_id) == "125422688":
                            t_125_low = (target_mod_name or "").lower()
                            if (
                                "gradeschool_homework" in t_125_low
                                or "override_gradeschool" in t_125_low
                                or "homework override" in t_125_low
                            ):
                                hw_f = next(
                                    ((fn, dl) for _, fn, dl in files if "override_gradeschool_homework" in fn.lower()),
                                    None,
                                )
                                if hw_f:
                                    best_fn, best_dl = hw_f
                                requires_option_modal = False
                            else:
                                kp_files = sorted(
                                    [
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if "v1_ea_homework" in fn.lower() or "v2_custom_homework" in fn.lower()
                                    ],
                                    key=lambda x: (0 if "v1_ea_homework" in x[0].lower() else 1, x[0].lower()),
                                )
                                seen_kp: set[str] = set()
                                for v_fn, v_dl in kp_files:
                                    if v_fn.lower() in seen_kp:
                                        continue
                                    seen_kp.add(v_fn.lower())
                                    is_v2 = "v2_custom_homework" in v_fn.lower()
                                    variant_choices.append({
                                        "file_name": v_fn,
                                        "download_url": v_dl,
                                        "label": (
                                            "kids_interactions_pack_v2_custom_homework (커스텀 숙제 버전 · 택1)"
                                            if is_v2
                                            else "kids_interactions_pack_v1_ea_homework (EA 기본 숙제 버전 · 택1)"
                                        ),
                                        "match_tokens": (
                                            ["v2_custom_homework"]
                                            if is_v2
                                            else ["v1_ea_homework"]
                                        ),
                                    })
                                if variant_choices:
                                    requires_option_modal = True
                                    preferred_idx = (
                                        1
                                        if ("v2" in t_125_low or "custom_homework" in t_125_low) and len(variant_choices) > 1
                                        else 0
                                    )
                                    best_fn = variant_choices[preferred_idx]["file_name"]
                                    best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.03.20"
                        elif str(post_id) == "160426834":
                            t_160_low = (target_mod_name or "").lower()
                            gm_files = sorted(
                                [
                                    (fn, dl)
                                    for _, fn, dl in files
                                    if "v1_sickness_gtw" in fn.lower() or "v2_sickness_ailments_gtw_ebn" in fn.lower()
                                ],
                                key=lambda x: (0 if "v1_sickness_gtw" in x[0].lower() else 1, x[0].lower()),
                            )
                            seen_gm: set[str] = set()
                            for v_fn, v_dl in gm_files:
                                if v_fn.lower() in seen_gm:
                                    continue
                                seen_gm.add(v_fn.lower())
                                is_v2 = "v2_sickness_ailments" in v_fn.lower()
                                variant_choices.append({
                                    "file_name": v_fn,
                                    "download_url": v_dl,
                                    "label": (
                                        "giveMedicine_v2_sickness_ailments_GTW_EBN (질병+질환 · GTW+EBN · 택1)"
                                        if is_v2
                                        else "giveMedicine_v1_sickness_GTW (질병 전용 · GTW · 택1)"
                                    ),
                                    "match_tokens": (
                                        ["v2_sickness_ailments_gtw_ebn"]
                                        if is_v2
                                        else ["v1_sickness_gtw"]
                                    ),
                                })
                            if variant_choices:
                                requires_option_modal = True
                                preferred_idx = (
                                    1
                                    if ("v2" in t_160_low or "ebn" in t_160_low) and len(variant_choices) > 1
                                    else 0
                                )
                                best_fn = variant_choices[preferred_idx]["file_name"]
                                best_dl = variant_choices[preferred_idx]["download_url"]
                            ver_str = "2026.06.07"
                        elif str(post_id) == "149952231":
                            t_149_low = (target_mod_name or "").lower()
                            if (
                                "gameanim" in t_149_low
                                or "animation override" in t_149_low
                                or "anim_override" in t_149_low
                            ):
                                sel_149 = next(
                                    ((fn, dl) for _, fn, dl in files if "gameanim_override" in fn.lower()),
                                    None,
                                )
                            else:
                                sel_149 = next(
                                    (
                                        (fn, dl)
                                        for _, fn, dl in files
                                        if "functional_stroller" in fn.lower() and "gameanim_override" not in fn.lower()
                                    ),
                                    None,
                                )
                            if sel_149:
                                best_fn, best_dl = sel_149
                            ver_str = "2026.03.07"
                        elif str(post_id) == "152419156":
                            t_152_low = (target_mod_name or "").lower()
                            sel_152 = None
                            if "helios" in t_152_low:
                                sel_152 = next(((fn, dl) for _, fn, dl in files if "helios" in fn.lower()), None)
                            elif "charles" in t_152_low:
                                sel_152 = next(((fn, dl) for _, fn, dl in files if "charles" in fn.lower()), None)
                            elif "enchanted" in t_152_low:
                                sel_152 = next(((fn, dl) for _, fn, dl in files if "enchanted" in fn.lower()), None)
                            if sel_152:
                                best_fn, best_dl = sel_152
                            ver_str = "2026.03.25"

                        if (
                            (is_same_target_file and str(post_id) not in ("166618081", "158968693", "142863954", "176476758"))
                            or "wamtik" in best_fn.lower()
                            or str(post_id) in ("69121597", "69172769", "115299392", "151330104", "108516027", "130600688", "27751117", "44832679", "166429206", "159477437", "146833653", "114984579", "112677899", "111074342", "137123858", "125422688", "160426834", "149952231", "152419156")
                            or (str(post_id) == "142863954" and "ride together" not in best_fn.lower())
                        ):
                            matched_patreon_files = [(best_fn, best_dl)]
                        else:
                            seen_dl_urls: set[str] = {best_dl}
                            matched_patreon_files = [(best_fn, best_dl)]
                            for _, fn, dl in files:
                                if dl in seen_dl_urls:
                                    continue
                                if is_auxiliary_non_mod_archive(fn, target_mod_name):
                                    continue
                                seen_dl_urls.add(dl)
                                matched_patreon_files.append((fn, dl))
                        return {
                            "status": "free_direct",
                            "title": title,
                            "version": ver_str,
                            "file_name": best_fn,
                            "download_url": best_dl,
                            "page_url": post_url,
                            "all_files": matched_patreon_files,
                            "variant_choices": variant_choices if len(variant_choices) > 1 else [],
                            "requires_option_modal": requires_option_modal,
                        }

                    return {"status": "browser_required", "page_url": post_url}
            except NetworkSecurityError:
                raise
            except Exception:
                pass

        # 2) 제작자 메인/캠페인 URL인 경우 (예: https://www.patreon.com/weerbesu, https://www.patreon.com/roburky)
        try:
            r_page = _cached_safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
            if r_page.status_code == 200:
                m_camp = (
                    re.search(r"patreon-media/p/campaign/(\d+)/", r_page.text)
                    or re.search(r'"campaign_id"\s*:\s*"?(\d+)"?', r_page.text)
                    or re.search(r"api/campaigns/(\d+)", r_page.text)
                )
                if m_camp:
                    camp_id = m_camp.group(1)
                    api_posts = (
                        f"https://www.patreon.com/api/posts?filter[campaign_id]={camp_id}"
                        "&filter[is_draft]=false&sort=-published_at&page[count]=25"
                    )
                    rp = _cached_safe_https_get(api_posts, headers=headers, timeout=timeout)
                    if rp.status_code == 200:
                        pdata = rp.json()
                        media_map: Dict[str, Tuple[str, str]] = {}
                        for inc in pdata.get("included", []):
                            if inc.get("type") in ("media", "attachment"):
                                ia = inc.get("attributes", {})
                                fn = ia.get("file_name") or ""
                                dl = ia.get("download_url") or ia.get("url") or ""
                                if fn.lower().endswith((".package", ".ts4script", ".zip", ".rar", ".7z")) and dl and is_valid_https_url(dl):
                                    media_map[str(inc.get("id"))] = (fn, dl)

                        best_free_post = None
                        best_free_score = -1
                        best_ea_post = None
                        best_ea_score = -1

                        for post in pdata.get("data", []):
                            pa = post.get("attributes", {})
                            ptitle = pa.get("title") or ""
                            can_v = bool(pa.get("current_user_can_view"))
                            title_score = _match_score_mod_name(target_mod_name, ptitle)
                            if "poll" in ptitle.lower():
                                title_score -= 40

                            rel_media = (
                                post.get("relationships", {}).get("attachments_media", {}).get("data", [])
                                + post.get("relationships", {}).get("media", {}).get("data", [])
                                + post.get("relationships", {}).get("attachments", {}).get("data", [])
                            )
                            post_files: List[Tuple[int, str, str]] = []
                            best_att_score = -999
                            t_cat_camp = check_known_catalog(target_mod_name) if target_mod_name else None
                            for rm in rel_media:
                                mid = str(rm.get("id"))
                                if mid in media_map:
                                    fn, dl = media_map[mid]
                                    f_cat_camp = check_known_catalog(fn)
                                    if (
                                        t_cat_camp
                                        and f_cat_camp
                                        and t_cat_camp.get("matched_catalog") != f_cat_camp.get("matched_catalog")
                                    ):
                                        continue
                                    if t_cat_camp and _is_library_catalog_mismatch(
                                        t_cat_camp.get("matched_catalog", ""), fn
                                    ):
                                        continue
                                    f_score = _match_score_mod_name(target_mod_name, fn)
                                    if f_score > best_att_score:
                                        best_att_score = f_score
                                    post_files.append((f_score, fn, dl))

                            # 첨부파일 개수에 비례한 무조건 +25 가산을 제거해 무관한 모드의 캠페인 포스트 오매칭 차단
                            p_score = max(title_score, best_att_score)
                            if title_score > 0 and best_att_score > 0:
                                p_score += 10

                            if can_v and p_score > best_free_score and p_score >= 25:
                                best_free_score = p_score
                                best_free_post = (pa, post_files)
                            elif not can_v and p_score > best_ea_score and p_score >= 45:
                                best_ea_score = p_score
                                best_ea_post = pa

                        if best_free_post:
                            pa, post_files = best_free_post
                            ptitle = pa.get("title") or ""
                            raw_p_url = pa.get("url") or url
                            p_url = raw_p_url if is_valid_https_url(raw_p_url) else url
                            t_ver = extract_version_from_filename(ptitle)
                            ver_str = t_ver.lstrip("vV") if t_ver else ""
                            if post_files:
                                post_files.sort(key=lambda x: x[0], reverse=True)
                                best_fn, best_dl = post_files[0][1], post_files[0][2]
                                fn_v = extract_version_from_filename(best_fn)
                                if fn_v:
                                    ver_str = fn_v.lstrip("vV")
                                camp_mc_choices = _extract_more_columns_choices(post_files)
                                if camp_mc_choices and "more_cas_columns" in best_fn.lower():
                                    return {
                                        "status": "free_direct",
                                        "title": ptitle,
                                        "version": ver_str,
                                        "file_name": best_fn,
                                        "download_url": best_dl,
                                        "page_url": p_url,
                                        "all_files": [(best_fn, best_dl)],
                                        "variant_choices": camp_mc_choices if len(camp_mc_choices) > 1 else [],
                                        "requires_option_modal": True,
                                    }
                                return {
                                    "status": "free_direct",
                                    "title": ptitle,
                                    "version": ver_str,
                                    "file_name": best_fn,
                                    "download_url": best_dl,
                                    "page_url": p_url,
                                }
                            # 공개 포스트인데 첨부파일 대신 본문 내 외부 다운로드 링크(Itch.io 등)를 둔 경우
                            if _depth < 1 and p_url and p_url != url and is_valid_https_url(p_url):
                                try:
                                    sub_res = inspect_remote_mod_page(p_url, target_mod_name=target_mod_name, timeout=timeout, _depth=_depth + 1)
                                except NetworkSecurityError:
                                    sub_res = {}
                                if sub_res.get("status") == "free_direct":
                                    return sub_res

                        if best_ea_post:
                            ptitle = best_ea_post.get("title") or ""
                            raw_p_url = best_ea_post.get("url") or url
                            p_url = raw_p_url if is_valid_https_url(raw_p_url) else url
                            t_ver = extract_version_from_filename(ptitle)
                            ver_str = t_ver.lstrip("vV") if t_ver else ""
                            return {
                                "status": "early_access",
                                "title": ptitle,
                                "version": ver_str,
                                "page_url": p_url,
                            }
        except NetworkSecurityError:
            raise
        except Exception:
            pass

    # ==========================================================================
    # D. 일반 공식 웹사이트 및 Tumblr 포스트 내 다운로드 파일/외부 스토리지 링크 감지
    # ==========================================================================
    try:
        r_web = _cached_safe_https_get(url, headers={"User-Agent": headers["User-Agent"]}, timeout=timeout)
        if r_web.status_code == 200:
            soup = BeautifulSoup(r_web.text, "html.parser")
            direct_files: List[Tuple[int, str, str]] = []
            external_host_links: List[str] = []

            for a in soup.find_all("a", href=True):
                href = urllib.parse.urljoin(url, a["href"].strip())
                # Tumblr href.li 리다이렉트 래퍼 해제
                if "t.umblr.com/redirect" in href or "href.li/?" in href:
                    parsed_q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    if "z" in parsed_q and parsed_q["z"]:
                        href = parsed_q["z"][0]
                    elif "href.li/?" in href:
                        href = href.split("href.li/?", 1)[1]

                if not is_valid_https_url(href):
                    continue

                h_low = href.lower()
                path_part = urllib.parse.urlparse(href).path
                if path_part.lower().endswith((".zip", ".package", ".ts4script", ".rar", ".7z")):
                    fn = urllib.parse.unquote(path_part.split("/")[-1])
                    direct_files.append((_match_score_mod_name(target_mod_name, fn), fn, href))
                elif any(
                    dom in h_low
                    for dom in (
                        "simfileshare.net/download/",
                        "mediafire.com/file/",
                        "modthesims.info/d/",
                        ".itch.io/",
                        "curseforge.com/sims4/mods/",
                        "patreon.com/posts/",
                    )
                ):
                    if href not in external_host_links:
                        external_host_links.append(href)

            # 본문 텍스트에 노출된 SimFileShare / MediaFire URL도 추가 추출
            for m_ext in re.finditer(
                r'https://(?:www\.)?(?:simfileshare\.net/download/\d+/?|mediafire\.com/file/[^\s"\'<>]+)',
                r_web.text,
                flags=re.IGNORECASE,
            ):
                ext_u = m_ext.group(0)
                if is_valid_https_url(ext_u) and ext_u not in external_host_links:
                    external_host_links.append(ext_u)

            if direct_files:
                direct_files.sort(key=lambda x: x[0], reverse=True)
                best_dir_score, best_fn, best_dl = direct_files[0]
                t_cat_web = check_known_catalog(target_mod_name) if target_mod_name else None
                b_cat_web = check_known_catalog(best_fn)
                has_cat_conflict = bool(
                    t_cat_web and b_cat_web and t_cat_web.get("matched_catalog") != b_cat_web.get("matched_catalog")
                ) or bool(
                    t_cat_web and _is_library_catalog_mismatch(t_cat_web.get("matched_catalog", ""), best_fn)
                )
                is_same_cat_web = bool(
                    t_cat_web and b_cat_web and t_cat_web.get("matched_catalog") == b_cat_web.get("matched_catalog")
                )
                if not has_cat_conflict and (best_dir_score >= 20 or is_same_cat_web):
                    fn_ver = extract_version_from_filename(best_fn)
                    if not fn_ver:
                        m_sw_ver = (
                            re.search(r'"softwareVersion"\s*:\s*"v?([0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z0-9]*)"', r_web.text, flags=re.IGNORECASE)
                            or re.search(r'id=["\']version-badge["\'][^>]*>\s*v?([0-9]+\.[0-9]+(?:\.[0-9]+)*[a-z0-9]*)', r_web.text, flags=re.IGNORECASE)
                        )
                        if m_sw_ver:
                            fn_ver = f"v{m_sw_ver.group(1)}"
                    return {
                        "status": "free_direct",
                        "title": best_fn,
                        "version": fn_ver.lstrip("vV") if fn_ver else "",
                        "file_name": best_fn,
                        "download_url": best_dl,
                        "page_url": url,
                    }

            if _depth < 1 and external_host_links:
                for ext_u in external_host_links[:4]:
                    try:
                        sub_res = inspect_remote_mod_page(ext_u, target_mod_name=target_mod_name, timeout=timeout, _depth=_depth + 1)
                    except NetworkSecurityError:
                        continue
                    if sub_res.get("status") == "free_direct":
                        sub_res["page_url"] = url
                        return sub_res
    except NetworkSecurityError:
        raise
    except Exception:
        pass

    return {"status": "browser_required", "page_url": url}


def _is_creator_hub_or_root_url(url: str) -> bool:
    """특정 모드 개별 페이지가 아닌 제작자 루트/캠페인 허브 URL인지 판별합니다."""
    if not url:
        return False
    try:
        parsed = urllib.parse.urlparse(normalize_distribution_url(url).strip().lower())
    except Exception:
        return False
    host = (parsed.netloc or "").lstrip("www.")
    segs = [s for s in (parsed.path or "").split("/") if s]
    if not segs:
        return True
    if "patreon.com" in host:
        if segs == ["posts"]:
            return True
        if len(segs) == 1:
            return True
        if segs[0] in ("c", "cw") and len(segs) <= 2:
            return True
        if len(segs) == 2 and segs[1] == "posts":
            return True
    if "curseforge.com" in host and segs in (["sims4"], ["sims4", "mods"]):
        return True
    if "blog.naver.com" in host and len(segs) <= 1:
        return True
    return False


def is_safe_remote_file_match(
    target_name: str,
    folder_name: str = "",
    extracted_meta: Optional[Dict[str, Any]] = None,
    remote_info: Optional[Dict[str, Any]] = None,
    checked_url: str = "",
) -> Tuple[bool, int, str]:
    """원격 배포 페이지에서 감지된 다운로드 파일이 실제 로컬 모드와 일치하는지 교차 검증합니다.
    잘못된 모드를 자동 다운로드하는 리스크를 방지하기 위한 안전 게이트(Confidence Gate)입니다.
    """
    if not remote_info or remote_info.get("status") != "free_direct":
        return False, 0, "직접 다운로드 상태 아님"

    meta = extracted_meta or {}
    rem_fn = collapse_dotted_acronyms(str(remote_info.get("file_name") or ""))
    rem_title = collapse_dotted_acronyms(str(remote_info.get("title") or ""))
    page_u = str(remote_info.get("page_url") or checked_url or "")

    rem_fn_low = rem_fn.lower()
    target_norm = collapse_dotted_acronyms(target_name or "")
    target_low = target_norm.lower()
    if ("xmlinjector" in rem_fn_low or "xml_injector" in rem_fn_low) and not (
        "xml" in target_low and "injector" in target_low
    ):
        return False, 0, "XML Injector 파일 오매칭 차단"

    # 0) 알려진 카탈로그 간 교차 오매칭 우선 차단 (예: T.O.O.L -> Tmex-AllScenarios)
    cat_match = check_known_catalog(target_name) or check_known_catalog(target_norm)
    rem_cat = check_known_catalog(rem_fn) if rem_fn else None
    if cat_match and rem_cat and cat_match.get("matched_catalog") != rem_cat.get("matched_catalog"):
        return (
            False,
            0,
            f"카탈로그 불일치 차단 ({cat_match.get('matched_catalog')} != {rem_cat.get('matched_catalog')})",
        )
    if cat_match and rem_fn and _is_library_catalog_mismatch(cat_match.get("matched_catalog", ""), rem_fn):
        return False, 0, f"대상 모드 파일 불일치 차단 ({cat_match.get('matched_catalog')} vs {rem_fn})"

    # 1) 검증된 공식 카탈로그의 '개별 모드 페이지'이거나, 제작자 허브가 아닌 개별 내장 URL 일치 시 신뢰
    if cat_match:
        cat_urls = [
            normalize_distribution_url(lk[2] if len(lk) == 3 else lk[1]).lower().rstrip("/")
            for lk in cat_match.get("candidate_links", [])
        ]
        norm_page = normalize_distribution_url(page_u).lower().rstrip("/")
        if norm_page and any(
            not _is_creator_hub_or_root_url(cu)
            and not _is_creator_hub_or_root_url(norm_page)
            and (norm_page.startswith(cu) or cu.startswith(norm_page))
            for cu in cat_urls
        ):
            return True, 100, "공식 카탈로그 검증됨"

    embedded_urls = [u.lower().rstrip("/") for u in (meta.get("urls") or []) if u]
    if page_u:
        norm_p = normalize_distribution_url(page_u).lower().rstrip("/")
        if any(
            not _is_creator_hub_or_root_url(eu)
            and not _is_creator_hub_or_root_url(norm_p)
            and (norm_p.startswith(eu) or eu.startswith(norm_p))
            for eu in embedded_urls
        ):
            return True, 100, "파일 내장 공식 URL 일치"

    # 2) 로컬 기준 이름 후보군(파일명, 폴더명, 내부 매니페스트 모드명, 제작자명)과 원격(파일명, 포스트 제목, URL) 유사도 점수 측정
    local_queries = [
        q for q in (
            target_norm,
            collapse_dotted_acronyms(folder_name or ""),
            collapse_dotted_acronyms(meta.get("manifest_name") or ""),
            collapse_dotted_acronyms(meta.get("inferred_mod") or ""),
            f"{meta.get('inferred_creator', '')} {collapse_dotted_acronyms(meta.get('inferred_mod') or '')}".strip(),
        )
        if q and len(q.strip()) >= 2
    ]
    remote_combined = f"{rem_fn} {rem_title} {urllib.parse.unquote(page_u)}"

    best_score = 0
    for lq in local_queries:
        sc = max(
            _match_score_mod_name(lq, rem_fn),
            _match_score_mod_name(lq, f"{rem_fn} {rem_title}"),
            _match_score_mod_name(lq, remote_combined),
        )
        if sc > best_score:
            best_score = sc

    # 제작자명이 원격 URL이나 파일명/제목에 명시적으로 포함되어 있으면 가산점 부여
    # 단, 제작자 접두사(예: tmex-, sims4me_, littlemssam_)만 같고 실제 모드명이 전혀 일치하지 않는 다른 모드 오탐 방지
    creator = (meta.get("inferred_creator") or "").strip().lower()
    mod_only = collapse_dotted_acronyms(meta.get("manifest_name") or meta.get("inferred_mod") or "").strip()
    if mod_only and creator and mod_only.lower() != creator:
        mod_only_score = max(
            _match_score_mod_name(mod_only, rem_fn),
            _match_score_mod_name(mod_only, f"{rem_fn} {rem_title}"),
        )
        if mod_only_score <= 0:
            return False, 0, f"제작자만 동일하고 모드명 불일치 ({rem_fn})"

    if best_score > 0 and creator and len(creator) >= 3 and creator in remote_combined.lower():
        best_score += 20

    if best_score >= 25:
        return True, best_score, f"키워드 유사도 검증 통과 ({best_score}점)"

    return False, best_score, f"파일명/모드명 유사도 미달 ({best_score}점)"

