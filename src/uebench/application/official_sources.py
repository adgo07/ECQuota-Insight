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


def has_official_source(standard_id: str | object) -> bool:
    """Return ``True`` when a verified official page is registered."""
    return official_source_url(standard_id) is not None
