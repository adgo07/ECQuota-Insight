"""Pre-registered official source pages for the standards the software shows.

Owner decision: the software does not ship, store, mirror or directly open
standard PDF files.  The ordinary UI offers 「查看标准原文」 and opens a
**pre-registered, deterministic** page on 全国标准信息公共服务平台
(``std.samr.gov.cn``) or 国家标准全文公开系统 (``openstd.samr.gov.cn``),
both official standard services operated by 国家市场监督管理总局 / 国家标准化管理委员会.

Design constraints:

* This module contains **only fixed constants**.  It performs no network access
  and no text retrieval at runtime, it calls no search service, and it never
  guesses a page address from a search hit.  Registration is a deliberate,
  reviewed act recorded together with its evidence below.
* An address is registered here only after it has actually been fetched and
  confirmed to resolve *and* to be about that standard.
* Unregistered standards return ``None``.  The UI then disables the button and
  shows :data:`NO_OFFICIAL_SOURCE_LABEL` ("官方来源地址尚未登记").  Inventing a
  plausible-looking address would be worse than reporting the gap, because a
  wrong address silently misleads a user who is checking a legal limit value.


Verified registration
=====================

``gb-29446-2019`` -- GB 29446-2019《选煤电力消耗限额》
-----------------------------------------------------

Registered address::

    https://std.samr.gov.cn/gb/search/gbDetailed?id=9A0A4FA998CDD4A5E05397BE0A0AD02D

Verification evidence (page fetched with the agent page-fetch tool, HTTP 200,
fetched twice on separate calls with identical content; local clock at fetch time
showed 2026-10-05):

* The page is served under the title block ``国家标准`` and shows the standard
  name ``选煤电力消耗限额`` with the English title
  ``The norm of the power consumption of coal washing``.
* Its status line reads ``国家标准 强制性 现行`` (national standard, mandatory,
  currently in force).
* Its 基础信息 block states: 标准号 ``GB 29446-2019``; 发布日期 ``2019-12-17``;
  实施日期 ``2020-07-01``; 全部代替标准 ``GB 29446-2012``; 中国标准分类号
  ``F10``; 国际标准分类号 ``27.010``; 技术委员会 ``全国能源基础与管理标准化技术
  委员会``; 归口部门 ``国家标准委``.
* These values match this repository's own rule snapshot
  ``standards/development/scope-65/definitions/gb-29446-2019.json``
  (``number`` GB 29446-2019, ``title`` 选煤电力消耗限额,
  ``publication_date`` 2019-12-17, ``effective_date`` 2020-07-01), so the page
  and the shipped rules describe the same document.
* The address is the *standard* page, not a plan page.  The same content is also
  served by the plan-style query ``?mode=p&id=JQGs%2Ffh4xNM%3D``, while the bare
  ``?id=JQGs%2Ffh4xNM%3D`` form answers HTTP 404; the hex identifier used above
  is the canonical form this module registers.  The revision plan for the same
  title (``20261402-Q-469``, ``id=4C4597F6CA531E8EE06397BE0A0AECD3``) is a
  different document and is deliberately **not** registered.

GB 16780—2021：2026-11-11父任务独立读取官方公开元数据页，核对现行、
发布日期2021-10-11及实施2022-11-01。登记openstd.samr.gov.cn精确地址；
未将工具读取元数据表述为浏览器原文视觉验收。

GB 21342—2025：2026-11-18重新读取下方登记的国家标准全文公开系统页面，
核对标准号GB 21342-2025、标题焦炭单位产品能源消耗限额、现行，
发布日期2025-04-25、实施日期2026-05-01；与本仓标准身份一致。
仅登记固定官方页面，不抓取或分发PDF，不将元数据读取当作原生浏览器验收。
其余标准不推测地址。
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "NO_OFFICIAL_SOURCE_LABEL",
    "OFFICIAL_SOURCE_PLATFORM_HOME",
    "OFFICIAL_SOURCE_PLATFORM_NAME",
    "OFFICIAL_SOURCE_URLS",
    "VIEW_OFFICIAL_SOURCE_BUTTON_TEXT",
    "has_official_source",
    "official_source_platform_name",
    "official_source_url",
]


#: Human-readable identity of the platform the registered pages belong to.
OFFICIAL_SOURCE_PLATFORM_NAME: Final[str] = "全国标准信息公共服务平台"
OFFICIAL_SOURCE_PLATFORM_HOME: Final[str] = "https://std.samr.gov.cn/"


#: Canonical standard id -> verified official page.  Fixed constants only; see
#: the module docstring for each registration's verification evidence.
OFFICIAL_SOURCE_URLS: dict[str, str] = {
    "gb-21256-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=3BB9B7A579C230D931EF7F45E2DA5C05",
    "gb-21258-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5ECDC8DD7CCBDCBA21C3103D8473A77F",
    "gb-45247-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=3627D46BC09E598FDFBD4C3870A45CA4",
    "gb-31335-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=B985E2A3DA5542C77F6E914DA69908C4",
    "gb-21350-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=00D05C80DC378CB8ADE9C481234EDD8D",
    "gb-21257-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=E49F11C43C31BD89386C871B3D75F054",
    "gb-21343-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=FF563286A9D6FB07A9EF006AC64EA266",
    "gb-29140-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=443C1068D42AF5D7B5F73076352B5068",
    "gb-29449-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=C7F141BA9B677EA49B85D0C3DFF7B10C",
    "gb-29438-2012": "https://std.samr.gov.cn/gb/search/gbDetailed?id=71F772D7EC20D3A7E05397BE0A0AB82A",
    "gb-21252-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=9EC54F539227FD3DFEF723D8C2289457",
    "gb-21340-2019": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5CB1DAEFA1CDE5510AB6E9943A0E6951",
    "gb-30183-2013": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=0B1014ECF47D43A5F98DD1040B1F2785",
    "gb-30184-2013": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=C385C88F3C0A7B94BB1F91BF80E32211",
    "gb-36891-2018": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4F1E3481B46F90E16AA3BA67ACD26E96",
    "gb-29435-2012": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=282C52397EB468D6D2B5DCED27B0BF71",
    "gb-29447-2022": "https://std.samr.gov.cn/gb/search/gbDetailedCNF?id=F113142E3FD14B65E05397BE0A0A5AB9",
    "gb-21344-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4379F13AECC2F445EFDB629CDEB4A870",
    "gb-21345-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=C3476FF3135DC1131ED69638176BDB8B",
    "gb-25323-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=1AC5838391EDB47380A692125F5A7EC4",
    "gb-29141-2012": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=1B9ED32F76C60BF8FA59F1F15DDC55E7",
    "gb-29141-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=8836ECA91BD3B22A28570D35D8B21D41",
    "gb-29145-2023": "https://std.samr.gov.cn/gb/search/gbDetailed?id=cSwcMrhkeXA%3D&mode=p",
    "gb-29435-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=A5998295FAC676B7C86391356A185816",
    "gb-29447-2026": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=840273B02BDE1AD43E3CE1E707F3D386",
    "gb-29448-2022": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=E1EBA8E2BB1E25BD7D71C65DC9C0649C",
    "gb-29450-2012": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=349A9A98C0090B738FD1F541DCBDA5AC",
    "gb-30182-2013": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=F5B6F2414F7C15FA628458715028E5F7",
    "gb-30185-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=6748E505890163484CE72741CF7D8D3A",
    "gb-30251-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=C435B949AC4E107A19887F687477642F",
    "gb-30530-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=148219F6F63F168626D4CDDFD525F9D2",
    "gb-31823-2021": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=A8B30AEAFDAFE25DBCB92BC49F1B0651",
    "gb-31825-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=27B824B792BB0BC1CF30980AE3411F9B",
    "gb-31830-2024": "https://std.samr.gov.cn/gb/search/gbDetailed?id=D2ta8lUSxX4%3D&mode=p",
    "gb-32032-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=B268E46CD43CCE0EF203B95F3993D6FC",
    "gb-32044-2015": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7FD71F2FE92BC5585DA8C482496D2402",
    "gb-32047-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=FD4197AA490DD8F5038521420BB8EAB6",
    "gb-32051-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=DAC18F2C6C2B3B9C47F34CC093434B82",
    "gb-36887-2018": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7997DF7DB4549BEB6A28D6FE0FD65F6A",
    "gb-36889-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=405998A5A2F978987A9B9DA1CFFF4AE3",
    "gb-36890-2018": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=24AAB4E97AF47A1F10329F45AA8F0E0D",
    "gb-40877-2021": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=C80A53072205EE972B428EF3320C9524",
    "gb-40878-2021": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=877E109F22EA5491BCAB71D3A7552AEF",
    "gb-45246-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=414C651F4237CDBA21C70AB30480A56E",
    "gb-45549-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=065164EA34C008A87E8890885F5A1DCA",
    "gb-46029-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=48412ECEBF7578E4EDFA26F06CC3DF37",
    "gb-47835-2026": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=A2E81D5AC2AF63D51C603E31C61DE7C5",
    # 2026-11-25 逐项核对国家标准平台题录、标准版本及现行状态。
    "gb-21341-2022": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=D9F02652C6E387DAC1B8E38456F479C8",
    "gb-21346-2022": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=26157DFF9B64E6DEAB76156105CE930E",
    "gb-21347-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=C754221E7C2AC90D25D239A7A77AF56A",
    "gb-21351-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=BC1B167DC00C3975E4A9C90CC9F16EA6",
    "gb-21370-2017": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=0918126625A53D297B2D083FE4E46BD6",
    "gb-25324-2022": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=FF0F16A51CFC03A1BAEEC48DCAB49C15",
    "gb-29436-2023": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=B75FB04331D597D255E830175CAF6D15",
    "gb-29445-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7043EB594BD5ABD2DFA696645B96B0CF",
    "gb-29995-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5B85C53847B2E9A539178E125400CAA4",
    "gb-30180-2024": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=6142C24B8C115E93984C89692BCBB70F",
    "gb-30526-2019": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=6F51EED8D314AC04CFA4642EB9D519AC",
    "gb-33654-2017": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=875B940432BBE9EA4FE6621EC78EFA58",
    "gb-36888-2018": "https://std.samr.gov.cn/gb/search/gbDetailed?id=7AC3075CD354B4B1E05397BE0A0AC4DE",
    "gb-36892-2018": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=E5D583F06BE74D216DBBF633B7B4988B",
    "gb-38263-2019": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7C344F125FEDFB324891860636875FC2",
    "gb-21342-2025": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5DB2AFADA4980285095D82F5A23D947A",
    "gb-16780-2021": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=A98F40B6D901C95820E0B5DFDC3FCFF9",
    "gb-29446-2019": (
        "https://std.samr.gov.cn/gb/search/gbDetailed"
        "?id=9A0A4FA998CDD4A5E05397BE0A0AD02D"
    ),
}


#: UI text.  Shared constants so the wording cannot drift between screens.
VIEW_OFFICIAL_SOURCE_BUTTON_TEXT: Final[str] = "查看标准原文"
NO_OFFICIAL_SOURCE_LABEL: Final[str] = "官方来源地址尚未登记"


def _standard_id_of(value: object) -> str | None:
    """Resolve ``value`` to a canonical standard id, or ``None`` when unknown.

    Accepts a plain id string or any object exposing a string ``id`` (notably a
    ``StandardDefinition``), so UI call sites can pass whichever they hold.
    """
    if isinstance(value, str):
        return value
    candidate = getattr(value, "id", None)
    return candidate if isinstance(candidate, str) else None


def official_source_url(standard_id: str | object) -> str | None:
    """Return the registered official page for ``standard_id``.

    ``None`` means "not registered" -- the caller must disable the affordance and
    show :data:`NO_OFFICIAL_SOURCE_LABEL` rather than build an address itself.
    """
    resolved = _standard_id_of(standard_id)
    if resolved is None:
        return None
    return OFFICIAL_SOURCE_URLS.get(resolved)


def official_source_platform_name(url: str) -> str:
    """Name the service hosting a registered standard page."""
    if url.startswith("https://openstd.samr.gov.cn/"):
        return "国家标准全文公开系统"
    return OFFICIAL_SOURCE_PLATFORM_NAME


def has_official_source(standard_id: str | object) -> bool:
    """Return ``True`` when a verified official page is registered."""
    return official_source_url(standard_id) is not None
