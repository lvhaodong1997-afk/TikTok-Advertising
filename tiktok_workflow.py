from __future__ import annotations

import importlib.util
import csv
import sys
import time
import types
from datetime import datetime
from pathlib import Path
from typing import Any

from round_checkpoint import CheckpointContext


_COMPILED_PATH = Path(__file__).with_name("tiktok_workflow_compiled.pyc")
_SPEC = importlib.util.spec_from_file_location("_tiktok_workflow_compiled", _COMPILED_PATH)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"Cannot load compiled workflow module: {_COMPILED_PATH}")
_compiled = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _compiled
_SPEC.loader.exec_module(_compiled)


_STABLE_ROW_IDENTITY_JS = r"""
  const stableRowIdentity = (row) => {
    if (!row || !row.querySelectorAll) return '';
    const attributeNames = [
      'data-row-key',
      'data-ad-id',
      'data-advertisement-id',
      'data-entity-id',
      'data-item-key',
    ];
    const selector = attributeNames.map((name) => `[${name}]`).join(',');
    const elements = [row, ...Array.from(row.querySelectorAll(selector))];
    for (const element of elements) {
      for (const name of attributeNames) {
        const value = normalize(element.getAttribute && element.getAttribute(name));
        if (value) return `dom:${name}:${value}`;
      }
    }
    const idKeys = ['ad_id', 'advertisement_id', 'item_id', 'creative_id'];
    for (const link of Array.from(row.querySelectorAll('a[href]'))) {
      const rawHref = link.getAttribute('href') || '';
      try {
        const url = new URL(rawHref, window.location.href);
        for (const key of idKeys) {
          const value = normalize(url.searchParams.get(key));
          if (value) return `dom:href-${key}:${value}`;
        }
        const pathMatch = url.pathname.match(/(?:ad|ads|advertisement)[\/_-]([a-z0-9_-]{4,})/i);
        if (pathMatch) return `dom:href-path:${pathMatch[1]}`;
      } catch (error) {
        // Ignore malformed links and continue looking for another stable source.
      }
    }
    return '';
  };
"""


def _inject_script_before(script: str, marker: str, addition: str) -> str:
    if marker not in script:
        raise ImportError(f"Cannot patch compiled workflow script; marker not found: {marker}")
    return script.replace(marker, f"{addition}\n{marker}", 1)


_PAGE_CONTAINS_DEEP_ELEMENTS_MARKER = "  const deepElements = (root = document) => {"
_VIRTUAL_SLOT_TITLE_LOOKUP_JS = r"""
  const virtualSlotTitle = Array.from(document.querySelectorAll('[slot^="title-"]'))
    .find((el) => {
      const value = normalize(el.innerText || el.textContent || '');
      return value.includes(target);
    });
  if (virtualSlotTitle) {
    return {
      found: true,
      source: 'virtual_slot_title',
      slot: virtualSlotTitle.getAttribute('slot') || '',
    };
  }
"""
_compiled._PAGE_CONTAINS_TEXT_SCRIPT = _inject_script_before(
    _compiled._PAGE_CONTAINS_TEXT_SCRIPT,
    _PAGE_CONTAINS_DEEP_ELEMENTS_MARKER,
    _VIRTUAL_SLOT_TITLE_LOOKUP_JS,
)


_CONFIRM_CANDIDATES_MARKER = "  const candidates = Array.from(document.querySelectorAll('button,[role=\"button\"],a,div,span'))"
_DEEP_CONFIRM_ELEMENTS_JS = r"""
  const deepConfirmElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seen = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seen.has(current)) continue;
      seen.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        if (seen.has(el)) continue;
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
"""
_compiled._FIND_CONFIRM_BUTTON_SCRIPT = _inject_script_before(
    _compiled._FIND_CONFIRM_BUTTON_SCRIPT,
    _CONFIRM_CANDIDATES_MARKER,
    _DEEP_CONFIRM_ELEMENTS_JS,
).replace(
    _CONFIRM_CANDIDATES_MARKER,
    "  const candidates = deepConfirmElements()\n"
    "    .filter((el) => el.matches && el.matches('button,[role=\"button\"],a,div,span'))",
    1,
)
_SWITCH_CLOSE_DIALOG_CONFIRM_JS = r"""
  const switchCloseTitle = deepConfirmElements()
    .filter(visible)
    .find((el) => {
      const text = normalize(el.innerText || el.textContent || '');
      return text.includes('关闭切换开关');
    });
  if (switchCloseTitle) {
    const findSwitchCloseDialogRoot = (title) => {
      const switchCloseDialogRootCandidates = [];
      let current = title;
      for (let depth = 0; current && depth < 14; depth += 1) {
        if (current.nodeType !== 1) break;
        const text = normalize(current.innerText || current.textContent || '');
        const rect = current.getBoundingClientRect();
        const looksLikeDialog = (
          current.matches && current.matches('[role="dialog"],[class*="Modal"],[class*="modal"],[class*="Dialog"],[class*="dialog"]')
        ) || (
          text.includes('关闭切换开关') && (text.includes('确定') || text.includes('确认')) && text.includes('取消')
        );
        if (looksLikeDialog && visible(current) && rect.width >= 260 && rect.height >= 120) {
          switchCloseDialogRootCandidates.push(current);
        }
        current = current.parentElement || (current.getRootNode && current.getRootNode().host) || null;
      }
      return switchCloseDialogRootCandidates
        .sort((left, right) => {
          const leftRect = left.getBoundingClientRect();
          const rightRect = right.getBoundingClientRect();
          return leftRect.width * leftRect.height - rightRect.width * rightRect.height;
        })[0] || null;
    };
    const switchCloseDialog = findSwitchCloseDialogRoot(switchCloseTitle);
    const switchCloseSearchRoots = switchCloseDialog
      ? [switchCloseDialog, document]
      : [document];
    const pageWideSwitchCloseElements = deepConfirmElements(document);
    const switchCloseCandidates = switchCloseSearchRoots
      .flatMap((root) => root === document ? pageWideSwitchCloseElements : deepConfirmElements(root))
      .filter((el) => el.matches && el.matches('button,[role="button"],a,div,span'))
      .filter(visible)
      .map((el) => {
        const text = normalize(el.innerText || el.textContent || '');
        const clickable = el.closest('button,[role="button"],a,[class*="Button"],[class*="button"]') || el;
        const rect = clickable.getBoundingClientRect();
        return { el: clickable, text, rect };
      })
      .filter((item) => allowed.has(item.text) || item.text === '确定' || item.text === '确认')
      .filter((item) => item.text !== '取消')
      .filter((item) => visible(item.el))
      .filter((item) => item.rect.top > switchCloseTitle.getBoundingClientRect().top)
      .filter((item) => item.rect.width >= 40 && item.rect.width <= 280)
      .filter((item) => item.rect.height >= 24 && item.rect.height <= 72)
      .filter((item, index, items) => items.findIndex((candidate) => candidate.el === item.el) === index)
      .sort((left, right) => {
        const leftPrimary = left.text === '确定' ? 1 : 0;
        const rightPrimary = right.text === '确定' ? 1 : 0;
        if (leftPrimary !== rightPrimary) return rightPrimary - leftPrimary;
        const leftButton = left.el.matches('button,[role="button"]') ? 1 : 0;
        const rightButton = right.el.matches('button,[role="button"]') ? 1 : 0;
        if (leftButton !== rightButton) return rightButton - leftButton;
        if (Math.abs(left.rect.top - right.rect.top) > 4) return right.rect.top - left.rect.top;
        return right.rect.left - left.rect.left;
      });
    if (switchCloseCandidates[0]) {
      const candidate = switchCloseCandidates[0];
      return {
        found: true,
        text: candidate.text,
        target: selectorOf(candidate.el),
        source: 'switch_close_dialog',
        dialog_title: normalize(switchCloseTitle.innerText || switchCloseTitle.textContent || ''),
        x: candidate.rect.left + candidate.rect.width / 2,
        y: candidate.rect.top + candidate.rect.height / 2,
      };
    }
    return {
      found: false,
      reason: 'switch_close_dialog_confirm_not_found',
      dialog_title: normalize(switchCloseTitle.innerText || switchCloseTitle.textContent || ''),
    };
  }
"""
_compiled._FIND_CONFIRM_BUTTON_SCRIPT = _inject_script_before(
    _compiled._FIND_CONFIRM_BUTTON_SCRIPT,
    "  const candidates = deepConfirmElements()\n",
    _SWITCH_CLOSE_DIALOG_CONFIRM_JS,
)


_DETECT_TIKTOK_LANGUAGE_SCRIPT = r"""
() => {
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const bodyText = normalize(document.body && (document.body.innerText || document.body.textContent) || '');
  const htmlLang = normalize(document.documentElement && document.documentElement.lang || '');
  const chineseMarkers = ['推广系列', '广告组', '广告', '搜索并筛选', '自定义列', '中视频预设选项'];
  const nonChineseMarkers = ['Campaign', 'Ad group', 'Ads', 'Search and filter', 'Custom columns', 'Language'];
  const matchedChinese = chineseMarkers.filter((marker) => bodyText.includes(marker));
  const matchedNonChinese = nonChineseMarkers.filter((marker) => new RegExp(`\\b${marker}\\b`, 'i').test(bodyText));
  const langLooksChinese = /^zh\b|^zh-/i.test(htmlLang);
  return {
    is_chinese: langLooksChinese || matchedChinese.length >= 1,
    language: htmlLang || '',
    matched_markers: matchedChinese.length ? matchedChinese : matchedNonChinese,
    body_sample: bodyText.slice(0, 500),
  };
}
"""


_SWITCH_TIKTOK_LANGUAGE_TO_ZH_CN_SCRIPT = r"""
({ languageMenuTexts, simplifiedChineseTexts }) => {
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seenRoots = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seenRoots.has(current)) continue;
      seenRoots.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || ''
  );
  const attrsOf = (el) => normalize([
    el.getAttribute && el.getAttribute('aria-label'),
    el.getAttribute && el.getAttribute('title'),
    el.getAttribute && el.getAttribute('data-testid'),
    el.getAttribute && el.getAttribute('class'),
    el.getAttribute && el.getAttribute('role'),
  ].filter(Boolean).join(' '));
  const rejectWholePageTarget = (el) => {
    const tag = String(el && el.tagName || '').toLowerCase();
    return tag === 'html' || tag === 'body';
  };
  const clickableOf = (el) => {
    let current = el;
    for (let depth = 0; current && depth < 6; depth += 1) {
      if (rejectWholePageTarget(current)) return el;
      if (
        current.matches &&
        current.matches('button,[role="button"],a,[data-testid],[class*="Button"],[class*="button"],[class*="Select"],[class*="select"],[class*="Avatar"],[class*="avatar"]')
      ) {
        return current;
      }
      current = current.parentElement || null;
    }
    return el;
  };
  const clickTarget = (el) => {
    const target = clickableOf(el);
    if (!visible(target) || rejectWholePageTarget(target)) return null;
    target.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    target.click();
    const rect = target.getBoundingClientRect();
    return {
      clicked: true,
      text: textOf(el),
      target: target.tagName.toLowerCase(),
      test_id: target.getAttribute('data-testid') || '',
      x: rect.left + rect.width / 2,
      y: rect.top + rect.height / 2,
    };
  };
  const centerOf = (rect) => ({ x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 });
  const inTopLeftLauncherRegion = (rect) => {
    const center = centerOf(rect);
    return center.x >= 8 && center.x <= 115 && center.y >= 8 && center.y <= 72;
  };
  const isLeftSidebarIcon = (rect) => {
    const center = centerOf(rect);
    return center.x < 90 && center.y > 105;
  };
  const inAccountCardMoreRegion = (rect) => {
    const center = centerOf(rect);
    return center.x >= 250 && center.x <= 520 && center.y >= 70 && center.y <= 235 && !isLeftSidebarIcon(rect);
  };
  const compactClickTarget = (el) => {
    const rect = el.getBoundingClientRect();
    const text = textOf(el);
    const attrs = attrsOf(el);
    const tag = String(el.tagName || '').toLowerCase();
    const role = normalize(el.getAttribute && el.getAttribute('role'));
    if (rejectWholePageTarget(el)) return false;
    if (rect.width > 130 || rect.height > 80) return false;
    if (tag === 'button' || role === 'button') return true;
    if (/button|icon|avatar|launcher|app switcher|more|ellipsis|更多/i.test(attrs)) return true;
    return text.length <= 16 && Boolean(text);
  };
  const all = deepElements().filter(visible);
  const simplifiedTexts = (simplifiedChineseTexts || ['简体中文', '中文（简体）', 'Chinese (Simplified)', 'Simplified Chinese']);
  const languageTexts = (languageMenuTexts || ['语言', 'Language']);
  const businessMenuPattern = /TikTok for Business|Business Center|商务中心|用户设置|账号设置|Dashboard|Events Manager|Catalog Manager|Creative Library|Assets|Custom Reports|Payment|Account settings|More Tools/i;
  const hasBusinessMenu = all.some((el) => businessMenuPattern.test(textOf(el)));
  const hasLanguageMenuText = all.some((el) => {
    const text = textOf(el);
    return languageTexts.some((candidate) => text === candidate || text.includes(candidate));
  });
  const dialogCandidates = all.filter((el) => {
    const attrs = attrsOf(el);
    const text = textOf(el);
    return /dialog|modal|drawer|popover/i.test(attrs) || text === '语言' || text === 'Language';
  });
  const simplified = all.find((el) => {
    const text = textOf(el);
    return simplifiedTexts.some((candidate) => text === candidate || text.includes(candidate));
  });
  if (simplified) {
    const clicked = clickTarget(simplified);
    if (clicked) return { ...clicked, action: 'select_simplified_chinese' };
  }
  if (hasLanguageMenuText && dialogCandidates.length && !simplified) {
    return {
      clicked: false,
      action: 'simplified_chinese_option_not_found',
      reason: 'simplified_chinese_option_not_found',
      dialog_texts: dialogCandidates.map((el) => textOf(el)).filter(Boolean).slice(0, 20),
    };
  }
  const languageEntry = all.find((el) => {
    const text = textOf(el);
    if (!languageTexts.some((candidate) => text === candidate || text.includes(candidate))) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 20 && rect.height > 10;
  });
  if (languageEntry) {
    const clicked = clickTarget(languageEntry);
    if (clicked) return { ...clicked, action: 'open_language_menu' };
  }
  if (hasBusinessMenu && hasLanguageMenuText && !dialogCandidates.length) {
    return {
      clicked: false,
      action: 'language_dialog_not_found',
      reason: 'language_dialog_not_found',
      visible_texts: all.map((el) => textOf(el)).filter(Boolean).slice(0, 20),
    };
  }
  const hasAccountMorePopup = all.some((el) => {
    const attrs = attrsOf(el);
    const rect = el.getBoundingClientRect();
    return /popover|dropdown|menu|portal|floating/i.test(attrs) && rect.left >= 120 && rect.top >= 60 && rect.top <= 330;
  });
  if (hasBusinessMenu && hasAccountMorePopup && !hasLanguageMenuText) {
    return {
      clicked: false,
      action: 'language_menu_item_not_found',
      reason: 'language_menu_item_not_found',
      visible_texts: all.map((el) => textOf(el)).filter(Boolean).slice(0, 20),
    };
  }
  if (!hasBusinessMenu) {
    const launcherCandidates = all
      .filter((el) => {
        if (rejectWholePageTarget(el)) return false;
        const text = textOf(el);
        const attrs = attrsOf(el);
        const haystack = `${text} ${attrs}`;
        const rect = el.getBoundingClientRect();
        if (!inTopLeftLauncherRegion(rect)) return false;
        if (!compactClickTarget(el)) return false;
        if (/launcher|app switcher|business|profile|avatar|account|menu|TikTok|九宫格|账号|账户|头像/i.test(haystack)) return true;
        const role = normalize(el.getAttribute && el.getAttribute('role'));
        const tag = String(el.tagName || '').toLowerCase();
        return tag === 'button' || role === 'button' || Boolean(el.onclick);
      })
      .map((el) => ({ el, rect: el.getBoundingClientRect(), text: textOf(el), attrs: attrsOf(el) }))
      .sort((left, right) => {
        const leftText = left.text ? 0 : 1;
        const rightText = right.text ? 0 : 1;
        if (leftText !== rightText) return rightText - leftText;
        if (Math.abs(left.rect.left - right.rect.left) > 8) return left.rect.left - right.rect.left;
        return left.rect.top - right.rect.top;
      });
    if (launcherCandidates[0]) {
      const clicked = clickTarget(launcherCandidates[0].el);
      if (clicked) return { ...clicked, action: 'open_business_launcher' };
    }
    return {
      clicked: false,
      action: 'business_menu_not_opened',
      reason: 'business_menu_not_opened',
      visible_texts: all.map((el) => textOf(el)).filter(Boolean).slice(0, 20),
    };
  }
  const moreCandidates = all
    .filter((el) => {
      if (rejectWholePageTarget(el)) return false;
      const text = textOf(el);
      const attrs = attrsOf(el);
      const rect = el.getBoundingClientRect();
      if (!inAccountCardMoreRegion(rect)) return false;
      if (!compactClickTarget(el)) return false;
      if (/^(\.\.\.|…|⋯)$/.test(text)) return true;
      if (/more|more options|ellipsis|更多|更多操作/i.test(attrs)) return true;
      return text.length <= 32 && /^(more|more options|更多|更多操作)$/i.test(text);
    })
    .map((el) => ({ el, rect: el.getBoundingClientRect(), text: textOf(el), attrs: attrsOf(el) }))
    .sort((left, right) => {
      if (hasBusinessMenu && Math.abs(right.rect.right - left.rect.right) > 8) return right.rect.right - left.rect.right;
      if (Math.abs(left.rect.top - right.rect.top) > 8) return left.rect.top - right.rect.top;
      return left.rect.left - right.rect.left;
    });
  if (moreCandidates[0]) {
    const clicked = clickTarget(moreCandidates[0].el);
    if (clicked) return { ...clicked, action: 'open_user_more_menu' };
  }
  if (hasBusinessMenu) {
    return {
      clicked: false,
      action: 'user_more_button_not_found',
      reason: 'user_more_button_not_found',
      red_box_region: 'account_card_more',
      visible_texts: all.map((el) => textOf(el)).filter(Boolean).slice(0, 20),
    };
  }
  const accountCandidates = all
    .filter((el) => {
      if (rejectWholePageTarget(el)) return false;
      const text = textOf(el);
      const id = String(el.getAttribute && (el.getAttribute('data-testid') || el.getAttribute('aria-label') || el.className || '') || '');
      return /account|profile|avatar|user|setting|settings|账户|账号|设置/i.test(`${text} ${id}`);
    })
    .map((el) => ({ el, rect: el.getBoundingClientRect(), text: textOf(el) }))
    .filter((item) => item.rect.top < 260 || item.rect.right > window.innerWidth - 360)
    .sort((left, right) => {
      if (Math.abs(left.rect.top - right.rect.top) > 8) return left.rect.top - right.rect.top;
      return right.rect.right - left.rect.right;
    });
  if (accountCandidates[0]) {
    const clicked = clickTarget(accountCandidates[0].el);
    if (clicked) return { ...clicked, action: 'open_account_menu' };
  }
  return {
    clicked: false,
    action: 'language_launcher_not_found',
    reason: 'language_launcher_not_found',
    visible_texts: all.map((el) => textOf(el)).filter(Boolean).slice(0, 20),
  };
}
"""

_TIKTOK_LANGUAGE_LAUNCHER_COORDINATE = (38, 35)


_COPY_DIALOG_ROOTS_WITH_BODY = "[role=\"dialog\"],[class*=\"Modal\"],[class*=\"modal\"],[class*=\"Dialog\"],body"
_COPY_DIALOG_ROOTS_ONLY = "[role=\"dialog\"],[class*=\"Modal\"],[class*=\"modal\"],[class*=\"Dialog\"]"
_compiled._CONFIRM_ADGROUP_COPY_MODAL_SCRIPT = _compiled._CONFIRM_ADGROUP_COPY_MODAL_SCRIPT.replace(
    _COPY_DIALOG_ROOTS_WITH_BODY,
    _COPY_DIALOG_ROOTS_ONLY,
    1,
).replace(
    ") || document.body;",
    ");\n  if (!dialog) return { found: false, reason: 'copy_dialog_not_found', new_adgroup_name: '' };",
    1,
)

_compiled._CONFIRM_ADGROUP_COPY_MODAL_SCRIPT = r"""
({ buttonText }) => {
  buttonText = String(buttonText || '复制').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seenRoots = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seenRoots.has(current)) continue;
      seenRoots.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const dialogs = deepElements().filter((el) => el.matches && el.matches(
    '[role="dialog"],[class*="Modal"],[class*="modal"],[class*="Dialog"]'
  )).filter(visible);
  const standardDialog = dialogs.find((el) => {
    const text = normalize(el.innerText || el.textContent || '');
    return text.includes('复制广告组') && text.includes('广告组名称');
  });
  const copyDialogFromTitle = () => {
    const titles = deepElements()
      .filter(visible)
      .filter((el) => normalize(el.innerText || el.textContent || '') === '复制广告组');
    const containers = [];
    for (const title of titles) {
      let current = title.parentElement || (title.getRootNode && title.getRootNode().host) || null;
      for (let depth = 0; current && depth < 12; depth += 1) {
        if (current === document.body || current === document.documentElement) break;
        const root = current.getRootNode && current.getRootNode();
        const next = current.parentElement || (root && root.host) || null;
        const text = normalize(current.innerText || current.textContent || '');
        const rect = current.getBoundingClientRect();
        if (
          text.includes('广告组名称')
          && text.includes('复制数量')
          && text.includes('取消')
          && visible(current)
          && rect.width >= 300
          && rect.height >= 250
        ) {
          containers.push(current);
        }
        current = next;
      }
    }
    return containers.sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      return leftRect.width * leftRect.height - rightRect.width * rightRect.height;
    })[0] || null;
  };
  const dialog = standardDialog || copyDialogFromTitle();
  if (!dialog) {
    return { found: false, reason: 'copy_dialog_not_found', new_adgroup_name: '' };
  }

  const dialogElements = deepElements(dialog);
  const labels = dialogElements
    .filter(visible)
    .filter((el) => normalize(el.innerText || el.textContent || '') === '广告组名称')
    .sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      return leftRect.width * leftRect.height - rightRect.width * rightRect.height;
    });
  const nameLabel = labels[0];
  const textInputs = dialogElements
    .filter((el) => el.matches && el.matches('input,textarea'))
    .filter(visible)
    .filter((el) => String(el.type || '').toLowerCase() !== 'checkbox');
  let nameInput = null;
  if (nameLabel) {
    const labelRect = nameLabel.getBoundingClientRect();
    nameInput = textInputs
      .filter((el) => {
        const rect = el.getBoundingClientRect();
        return rect.top >= labelRect.bottom - 8 && rect.top <= labelRect.bottom + 100;
      })
      .sort((left, right) => {
        const leftRect = left.getBoundingClientRect();
        const rightRect = right.getBoundingClientRect();
        return leftRect.top - rightRect.top || rightRect.width - leftRect.width;
      })[0] || null;
  }
  if (!nameInput) {
    nameInput = textInputs.find((el) => normalize(el.value || el.getAttribute('value') || '').includes('副本')) || null;
  }
  const newAdgroupName = nameInput
    ? normalize(nameInput.value || nameInput.getAttribute('value') || '')
    : '';
  if (!nameInput || !newAdgroupName) {
    return { found: false, reason: 'copy_name_input_not_found', new_adgroup_name: newAdgroupName };
  }

  const dialogRect = dialog.getBoundingClientRect();
  const nameInputRect = nameInput.getBoundingClientRect();
  const checkboxRects = dialogElements
    .filter((el) => el.matches && el.matches('input[type="checkbox"],[role="checkbox"]'))
    .filter(visible)
    .map((el) => el.getBoundingClientRect());
  const intersectsVertically = (left, right, padding = 0) => (
    left.top <= right.bottom + padding && left.bottom >= right.top - padding
  );
  const intersectsHorizontally = (left, right, padding = 0) => (
    left.left <= right.right + padding && left.right >= right.left - padding
  );
  const isBottomConfirmCandidate = (el) => {
    const rect = el.getBoundingClientRect();
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    if (rect.width < 20 || rect.height < 16) return false;
    if (rect.width > dialogRect.width * 0.4 || rect.height > 90) return false;
    if (rect.top < nameInputRect.bottom + 12) return false;
    if (centerY < dialogRect.top + dialogRect.height * 0.62) return false;
    if (centerX < dialogRect.left + dialogRect.width * 0.5) return false;
    if (checkboxRects.some((checkboxRect) => (
      intersectsVertically(rect, checkboxRect, 10) && intersectsHorizontally(rect, checkboxRect, 24)
    ))) return false;
    return true;
  };
  const mostlySameTarget = (left, right) => {
    const leftRect = left.getBoundingClientRect();
    const rightRect = right.getBoundingClientRect();
    const leftCenterX = leftRect.left + leftRect.width / 2;
    const leftCenterY = leftRect.top + leftRect.height / 2;
    const rightCenterX = rightRect.left + rightRect.width / 2;
    const rightCenterY = rightRect.top + rightRect.height / 2;
    const centersClose = Math.abs(leftCenterX - rightCenterX) <= 24 && Math.abs(leftCenterY - rightCenterY) <= 18;
    const centerInside =
      rightCenterX >= leftRect.left && rightCenterX <= leftRect.right
      && rightCenterY >= leftRect.top && rightCenterY <= leftRect.bottom;
    return centersClose || centerInside;
  };
  const resolveCopyButtons = (candidates) => {
    if (candidates.length <= 1) return candidates;
    const ranked = [...candidates].sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      const leftArea = leftRect.width * leftRect.height;
      const rightArea = rightRect.width * rightRect.height;
      return rightArea - leftArea || rightRect.left - leftRect.left || rightRect.top - leftRect.top;
    });
    const primary = ranked[0];
    if (ranked.every((candidate) => mostlySameTarget(primary, candidate))) {
      return [primary];
    }
    return ranked;
  };
  const buttonCandidates = dialogElements.filter((el) => el.matches && el.matches(
    'button,[role="button"],ks-button-1-1-1n,ks-button-1-1-1g,span,div'
  )).filter(visible).filter((el) => {
    const text = normalize(el.innerText || el.textContent || el.getAttribute('aria-label') || '');
    return text === buttonText;
  }).filter(isBottomConfirmCandidate);
  const byRect = new Map();
  for (const candidate of buttonCandidates) {
    const rect = candidate.getBoundingClientRect();
    const key = `${Math.round(rect.left)}:${Math.round(rect.top)}:${Math.round(rect.width)}:${Math.round(rect.height)}`;
    if (!byRect.has(key)) byRect.set(key, candidate);
  }
  const copyButtons = resolveCopyButtons(Array.from(byRect.values()));
  if (copyButtons.length !== 1) {
    const exactTextElements = dialogElements
      .filter(visible)
      .filter((el) => normalize(el.innerText || el.textContent || el.getAttribute('aria-label') || '') === buttonText)
      .slice(0, 12)
      .map((el) => {
        const rect = el.getBoundingClientRect();
        return {
          tag: String(el.tagName || '').toLowerCase(),
          role: el.getAttribute('role') || '',
          class_name: String(el.className || '').slice(0, 240),
          test_id: el.getAttribute('data-testid') || '',
          x: rect.left + rect.width / 2,
          y: rect.top + rect.height / 2,
          width: rect.width,
          height: rect.height,
          parent_tag: String(el.parentElement && el.parentElement.tagName || '').toLowerCase(),
          parent_class: String(el.parentElement && el.parentElement.className || '').slice(0, 240),
        };
      });
    return {
      found: false,
      reason: copyButtons.length ? 'copy_button_ambiguous' : 'copy_button_not_found',
      matches: copyButtons.length,
      new_adgroup_name: newAdgroupName,
      exact_text_elements: exactTextElements,
    };
  }
  const target = copyButtons[0];
  const rect = target.getBoundingClientRect();
  return {
    found: true,
    target: 'copy_modal_confirm',
    new_adgroup_name: newAdgroupName,
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
}
"""


_COPY_ADGROUP_DIALOG_PRESENT_SCRIPT = r"""
() => {
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const candidates = Array.from(document.querySelectorAll('[role="dialog"],[class*="Modal"],[class*="modal"],[class*="Dialog"]'))
    .filter(visible);
  return candidates.some((el) => {
    const text = normalize(el.innerText || el.textContent || '');
    return text.includes('复制广告组') && text.includes('广告组名称');
  });
}
"""


_TOP_MORE_BUTTON_SCRIPT = r"""
({ buttonText }) => {
  buttonText = String(buttonText || '更多').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const candidates = Array.from(document.querySelectorAll(
    'button,[role="button"],a,ks-button-1-1-1n,ks-button-1-1-1g,div,span'
  )).filter((el) => {
    if (!visible(el)) return false;
    if (el.closest('[role="dialog"],ks-dialog-1-1-1n,[class*="modal"],[class*="Modal"]')) return false;
    const rect = el.getBoundingClientRect();
    const text = normalize(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || '');
    return text === buttonText && rect.top >= 170 && rect.top <= 330 && rect.left > window.innerWidth * 0.55;
  }).sort((left, right) => {
    const leftRect = left.getBoundingClientRect();
    const rightRect = right.getBoundingClientRect();
    const leftArea = leftRect.width * leftRect.height;
    const rightArea = rightRect.width * rightRect.height;
    return leftArea - rightArea || rightRect.left - leftRect.left;
  });
  const target = candidates[0] || null;
  if (!target) return { found: false, reason: 'top_more_not_found' };
  const rect = target.getBoundingClientRect();
  return {
    found: true,
    target: 'top_more',
    text: normalize(target.innerText || target.textContent || ''),
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
}
"""


_VISIBLE_COPY_MENU_OPTION_SCRIPT = r"""
({ optionText }) => {
  optionText = String(optionText || '复制').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const candidates = Array.from(document.querySelectorAll(
    '[role="menuitem"],li,button,[role="button"],a,ks-menu-item,div,span'
  )).filter((el) => {
    if (!visible(el)) return false;
    const rect = el.getBoundingClientRect();
    const text = normalize(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || '');
    if (text !== optionText) return false;
    if (rect.top < 170 || rect.left < window.innerWidth * 0.45) return false;
    return true;
  }).sort((left, right) => {
    const leftRect = left.getBoundingClientRect();
    const rightRect = right.getBoundingClientRect();
    const leftSemantic = left.matches && left.matches('[role="menuitem"],li,button,[role="button"],a,ks-menu-item') ? 0 : 1;
    const rightSemantic = right.matches && right.matches('[role="menuitem"],li,button,[role="button"],a,ks-menu-item') ? 0 : 1;
    if (leftSemantic !== rightSemantic) return leftSemantic - rightSemantic;
    return (leftRect.width * leftRect.height) - (rightRect.width * rightRect.height);
  });
  const target = candidates[0] || null;
  if (!target) return { found: false, reason: 'copy_menu_option_not_found' };
  const rect = target.getBoundingClientRect();
  return {
    found: true,
    target: 'copy_menu_option',
    text: normalize(target.innerText || target.textContent || ''),
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
}
"""


_EXTRACT_ROWS_MARKER = "  return candidates.map((row, rowIndex) => {"
_compiled._EXTRACT_TABLE_ROWS_SCRIPT = _inject_script_before(
    _compiled._EXTRACT_TABLE_ROWS_SCRIPT,
    _EXTRACT_ROWS_MARKER,
    _STABLE_ROW_IDENTITY_JS,
)
_EXTRACT_SWITCH_FIELD = "      switch_on: detectSwitch(row),"
if _EXTRACT_SWITCH_FIELD not in _compiled._EXTRACT_TABLE_ROWS_SCRIPT:
    raise ImportError("Cannot patch compiled workflow row payload")
_compiled._EXTRACT_TABLE_ROWS_SCRIPT = _compiled._EXTRACT_TABLE_ROWS_SCRIPT.replace(
    _EXTRACT_SWITCH_FIELD,
    "      stable_row_id: stableRowIdentity(row),\n" + _EXTRACT_SWITCH_FIELD,
    1,
)


_VIRTUAL_SLOT_CELLS_JS = r"""
  const slotFieldNames = [
    'campaign_status',
    'campaign_name',
    'adgroup_status',
    'adgroup_name',
    'creative_status',
    'creative_name',
    'ad_status',
    'ad_name',
    'ad_net_follow',
    'stat_cost',
    'switch',
  ];
  const parseSlot = (slotValue) => {
    if (!slotValue || !slotValue.startsWith('cell-')) return null;
    const payload = slotValue.slice(5);
    let field = slotFieldNames.find((candidate) => payload.endsWith(`_${candidate}`)) || '';
    if (!field) {
      const customMetric = payload.match(/_(custom_metric_[a-z0-9_]+)$/i);
      field = customMetric ? customMetric[1] : '';
    }
    if (!field) return null;
    const rowId = payload.slice(0, -(field.length + 1));
    return rowId ? { rowId, field } : null;
  };
  const representative = (container, field) => {
    if (field === 'switch') {
      const switchEl = container.querySelector('[role="switch"],button[aria-checked],input[type="checkbox"],[class*="switch"],[class*="Switch"]');
      if (switchEl && visible(switchEl)) return switchEl;
    }
    const candidates = Array.from(container.querySelectorAll('*'))
      .filter(visible)
      .map((el) => ({ el, text: textOf(el), rect: el.getBoundingClientRect() }))
      .filter((item) => item.rect.width > 0 && item.rect.height > 0)
      .sort((left, right) => {
        const leftTextPenalty = left.text ? 0 : 1;
        const rightTextPenalty = right.text ? 0 : 1;
        if (leftTextPenalty !== rightTextPenalty) return leftTextPenalty - rightTextPenalty;
        return left.rect.width * left.rect.height - right.rect.width * right.rect.height;
      });
    return candidates[0] ? candidates[0].el : null;
  };
  const slotCells = Array.from(root.querySelectorAll('[slot^="cell-"]'))
    .map((container) => {
      const parsed = parseSlot(container.getAttribute('slot') || '');
      if (!parsed) return null;
      const target = representative(container, parsed.field);
      if (!target) return null;
      const rect = target.getBoundingClientRect();
      const switchEl = parsed.field === 'switch'
        ? (target.matches('[role="switch"],button[aria-checked],input[type="checkbox"],[class*="switch"],[class*="Switch"]')
          ? target
          : target.querySelector('[role="switch"],button[aria-checked],input[type="checkbox"],[class*="switch"],[class*="Switch"]'))
        : null;
      return {
        row_id: parsed.rowId,
        field: parsed.field,
        text: textOf(container),
        checked: switchEl ? detectSwitch(switchEl) : null,
        x: rect.left,
        y: rect.top,
        width: rect.width,
        height: rect.height,
      };
    })
    .filter(Boolean);
"""
_VIRTUAL_RETURN_MARKER = "  return { headers, texts, switches };"
_compiled._EXTRACT_VIRTUAL_TABLE_SNAPSHOT_SCRIPT = _inject_script_before(
    _compiled._EXTRACT_VIRTUAL_TABLE_SNAPSHOT_SCRIPT,
    _VIRTUAL_RETURN_MARKER,
    _VIRTUAL_SLOT_CELLS_JS,
).replace(
    _VIRTUAL_RETURN_MARKER,
    "  return { headers, texts, switches, slot_cells: slotCells };",
    1,
)


_CLICK_SWITCH_MARKER = "  const rowSelectors = ['tr', '[role=\"row\"]', '[class*=\"table-row\"]', '[class*=\"TableRow\"]', '[data-e2e*=\"row\"]'];"
_IDENTITY_SWITCH_LOOKUP_JS = _STABLE_ROW_IDENTITY_JS + r"""
  if (rowIdentity) {
    const slotIdentityPrefix = 'dom:slot-row:';
    if (rowIdentity.startsWith(slotIdentityPrefix)) {
      const slotRowId = rowIdentity.slice(slotIdentityPrefix.length);
      const expectedSlot = `cell-${slotRowId}_switch`;
      const slotContainers = Array.from(document.querySelectorAll('[slot^="cell-"]'))
        .filter((container) => container.getAttribute('slot') === expectedSlot);
      const slotSwitches = [];
      const seenSlotSwitches = new Set();
      for (const container of slotContainers) {
        const semanticSwitch = Array.from(container.querySelectorAll(switchSelectors)).find(visible);
        const visual = semanticSwitch ? null : visualSwitch(container);
        const switchEl = semanticSwitch || (visual && visual.el);
        if (!switchEl || seenSlotSwitches.has(switchEl)) continue;
        seenSlotSwitches.add(switchEl);
        slotSwitches.push({ switchEl, target: semanticSwitch ? selectorOf(switchEl) : 'visual_toggle_in_slot_row' });
      }
      if (slotSwitches.length !== 1) {
        return {
          found: false,
          reason: slotSwitches.length ? 'stable_slot_identity_ambiguous' : 'stable_slot_identity_not_found',
          row_identity: rowIdentity,
          matches: slotSwitches.length,
        };
      }
      return switchResult(slotSwitches[0].switchEl, slotSwitches[0].target);
    }
    const identityRowSelectors = ['tr', '[role="row"]', '[class*="table-row"]', '[class*="TableRow"]', '[data-e2e*="row"]', '[data-row-key]'];
    const identityRows = [];
    const seenRows = new Set();
    for (const selector of identityRowSelectors) {
      for (const row of Array.from(document.querySelectorAll(selector))) {
        if (seenRows.has(row) || !visible(row)) continue;
        seenRows.add(row);
        if (stableRowIdentity(row) !== rowIdentity) continue;
        if (!normalize(row.innerText || row.textContent || '').includes(rowText)) continue;
        identityRows.push(row);
      }
    }
    const switchCandidates = [];
    const seenSwitches = new Set();
    for (const row of identityRows) {
      const semanticSwitch = Array.from(row.querySelectorAll(switchSelectors)).find(visible);
      const visual = semanticSwitch ? null : visualSwitch(row);
      const switchEl = semanticSwitch || (visual && visual.el);
      if (!switchEl || seenSwitches.has(switchEl)) continue;
      seenSwitches.add(switchEl);
      switchCandidates.push({ switchEl, target: semanticSwitch ? selectorOf(switchEl) : 'visual_toggle_in_stable_row' });
    }
    if (switchCandidates.length !== 1) {
      return {
        found: false,
        reason: switchCandidates.length ? 'stable_identity_ambiguous' : 'stable_identity_not_found',
        row_identity: rowIdentity,
        matches: switchCandidates.length,
      };
    }
    return switchResult(switchCandidates[0].switchEl, switchCandidates[0].target);
  }
"""
_compiled._CLICK_ROW_SWITCH_SCRIPT = _compiled._CLICK_ROW_SWITCH_SCRIPT.replace(
    "({ rowText }) => {",
    "({ rowText, rowIdentity }) => {",
    1,
)
_compiled._CLICK_ROW_SWITCH_SCRIPT = _inject_script_before(
    _compiled._CLICK_ROW_SWITCH_SCRIPT,
    _CLICK_SWITCH_MARKER,
    _IDENTITY_SWITCH_LOOKUP_JS,
)


_compiled._CLICK_ROW_ACTION_TEXT_SCRIPT = r"""
({ rowText, actionText, rowIdentity }) => {
  rowText = String(rowText || '').trim();
  actionText = String(actionText || '').trim();
  rowIdentity = String(rowIdentity || '').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const rectPayload = (el, target, extra = {}) => {
    const rect = el.getBoundingClientRect();
    return {
      found: true,
      target,
      text: normalize(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || ''),
      x: rect.left + rect.width / 2,
      y: rect.top + rect.height / 2,
      ...extra,
    };
  };
  const deepElements = (root) => {
    const result = [];
    const queue = [root];
    const seenRoots = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seenRoots.has(current)) continue;
      seenRoots.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const actionTarget = (root) => {
    const selector = 'button,[role="button"],a,ks-button-1-1-1n,[class*="Button"],[class*="button"]';
    const candidates = [root, ...deepElements(root)].filter((el) => visible(el));
    const labels = candidates.filter((el) => {
      const text = normalize(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || '');
      return text.includes(actionText);
    });
    const targets = [];
    const seen = new Set();
    for (const label of labels) {
      const clickable = label.matches && label.matches(selector)
        ? label
        : (label.closest ? label.closest(selector) : null) || label;
      if (!visible(clickable) || seen.has(clickable)) continue;
      seen.add(clickable);
      targets.push(clickable);
    }
    if (!targets.length) return { target: null, matches: 0 };
    const exact = targets.filter((el) => normalize(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || '') === actionText);
    const narrowed = exact.length ? exact : targets;
    if (narrowed.length === 1) return { target: narrowed[0], matches: 1 };
    const ranked = narrowed.slice().sort((left, right) => {
      const leftSemantic = left.matches && left.matches(selector) ? 0 : 1;
      const rightSemantic = right.matches && right.matches(selector) ? 0 : 1;
      if (leftSemantic !== rightSemantic) return leftSemantic - rightSemantic;
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      return leftRect.width * leftRect.height - rightRect.width * rightRect.height;
    });
    const best = ranked[0];
    const bestRect = best.getBoundingClientRect();
    const tied = ranked.filter((el) => {
      const rect = el.getBoundingClientRect();
      return Math.abs(rect.left - bestRect.left) < 1 && Math.abs(rect.top - bestRect.top) < 1
        && Math.abs(rect.width - bestRect.width) < 1 && Math.abs(rect.height - bestRect.height) < 1;
    });
    return tied.length === ranked.length ? { target: best, matches: ranked.length } : { target: null, matches: ranked.length };
  };

  const slotPrefix = 'dom:slot-row:';
  let slotRowId = rowIdentity.startsWith(slotPrefix) ? rowIdentity.slice(slotPrefix.length) : '';
  const nameSlotSuffixes = ['_adgroup_name', '_ad_name'];
  const nameSlots = Array.from(document.querySelectorAll('[slot^="cell-"]')).filter((el) => {
    const slot = el.getAttribute('slot') || '';
    return nameSlotSuffixes.some((suffix) => slot.endsWith(suffix));
  });
  if (!slotRowId) {
    const exactNameSlots = nameSlots.filter((el) => normalize(el.innerText || el.textContent || '') === rowText);
    const matchingNameSlots = exactNameSlots.length
      ? exactNameSlots
      : nameSlots.filter((el) => normalize(el.innerText || el.textContent || '').includes(rowText));
    const rowIds = Array.from(new Set(matchingNameSlots.map((el) => {
      const slot = el.getAttribute('slot') || '';
      const suffix = nameSlotSuffixes.find((candidate) => slot.endsWith(candidate)) || '';
      return suffix ? slot.slice(5, -suffix.length) : '';
    }).filter(Boolean)));
    if (rowIds.length > 1) {
      return { found: false, reason: 'virtual_slot_name_ambiguous', rowText, matches: rowIds.length };
    }
    slotRowId = rowIds[0] || '';
  }
  if (slotRowId) {
    const expectedNameSlots = nameSlotSuffixes.map((suffix) => `cell-${slotRowId}${suffix}`);
    const nameCell = nameSlots.find((el) => expectedNameSlots.includes(el.getAttribute('slot') || ''));
    if (!nameCell) {
      return { found: false, reason: 'stable_slot_identity_not_found', rowText, row_identity: rowIdentity };
    }
    const nameText = normalize(nameCell.innerText || nameCell.textContent || '');
    if (rowText && !nameText.includes(rowText)) {
      return { found: false, reason: 'stable_slot_name_mismatch', rowText, row_text: nameText, row_identity: rowIdentity };
    }
    nameCell.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    const actualNameSlot = nameCell.getAttribute('slot') || '';
    const rowCells = Array.from(document.querySelectorAll('[slot^="cell-"]')).filter((el) => {
      const slot = el.getAttribute('slot') || '';
      return slot.startsWith(`cell-${slotRowId}_`) && slot !== actualNameSlot;
    });
    const matches = [];
    for (const cell of rowCells) {
      const found = actionTarget(cell);
      if (found.target) matches.push({ cell, target: found.target });
    }
    if (matches.length === 1) {
      return rectPayload(matches[0].target, 'virtual_slot_row_action', {
        row_identity: `dom:slot-row:${slotRowId}`,
        slot: matches[0].cell.getAttribute('slot') || '',
      });
    }
    if (matches.length > 1) {
      return { found: false, reason: 'virtual_slot_action_ambiguous', rowText, row_identity: rowIdentity, matches: matches.length };
    }
    return { found: false, reason: 'action_not_found', rowText, actionText, row_identity: rowIdentity, slot_row_id: slotRowId };
  }

  const rows = Array.from(document.querySelectorAll('[role="row"],tr,[class*="TableRow"],[class*="table-row"],[data-row-key]')).filter(visible);
  const matchingRows = rows.filter((candidate) => normalize(candidate.innerText || candidate.textContent || '').includes(rowText));
  if (matchingRows.length !== 1) {
    return { found: false, reason: matchingRows.length ? 'row_ambiguous' : 'row_not_found', rowText, matches: matchingRows.length };
  }
  const row = matchingRows[0];
  row.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  const found = actionTarget(row);
  if (found.target) return rectPayload(found.target, 'row_action_text');
  return { found: false, reason: 'action_not_found', rowText, actionText, row_text: normalize(row.innerText || row.textContent || '') };
}
"""


_compiled._REVEAL_ROW_ACTIONS_COLUMN_SCRIPT = r"""
({ rowText, rowIdentity }) => {
  rowText = String(rowText || '').trim();
  rowIdentity = String(rowIdentity || '').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const slotPrefix = 'dom:slot-row:';
  const slotRowId = rowIdentity.startsWith(slotPrefix) ? rowIdentity.slice(slotPrefix.length) : '';
  const nameSlotSuffixes = ['_adgroup_name', '_ad_name'];
  const nameSlots = Array.from(document.querySelectorAll('[slot^="cell-"]')).filter((el) => {
    const slot = el.getAttribute('slot') || '';
    return nameSlotSuffixes.some((suffix) => slot.endsWith(suffix));
  });
  const expectedNameSlots = slotRowId
    ? nameSlotSuffixes.map((suffix) => `cell-${slotRowId}${suffix}`)
    : [];
  const virtualNameCell = expectedNameSlots.length
    ? nameSlots.find((el) => expectedNameSlots.includes(el.getAttribute('slot') || ''))
    : nameSlots.find((el) => normalize(el.innerText || el.textContent || '') === rowText);
  const rows = Array.from(document.querySelectorAll('[role="row"],tr,[class*="TableRow"],[class*="table-row"],[data-row-key]')).filter(visible);
  const row = rows.find((candidate) => normalize(candidate.innerText || candidate.textContent || '').includes(rowText));
  const candidates = Array.from(document.querySelectorAll('div,section,main,[class*="table"],[class*="Table"],[class*="scroll"],[class*="Scroll"]'))
    .filter((el) => el.scrollWidth > el.clientWidth + 20);
  let changed = 0;
  let maxScrollLeft = 0;
  for (const el of candidates) {
    const before = el.scrollLeft || 0;
    el.scrollLeft = el.scrollWidth;
    if ((el.scrollLeft || 0) !== before) changed += 1;
    maxScrollLeft = Math.max(maxScrollLeft, el.scrollLeft || 0);
  }
  if (row) row.scrollIntoView({ block: 'center', inline: 'end', behavior: 'instant' });
  if (virtualNameCell) virtualNameCell.scrollIntoView({ block: 'center', inline: 'end', behavior: 'instant' });
  return {
    revealed: changed > 0,
    changed,
    scrollLeft: maxScrollLeft,
    scrollWidth: Math.max(0, ...candidates.map((el) => el.scrollWidth || 0)),
    row_found: Boolean(row || virtualNameCell),
    row_source: virtualNameCell ? 'virtual_slot' : (row ? 'conventional_row' : 'not_found'),
  };
}
"""


_compiled._VIRTUAL_ROW_HOVER_TARGET_SCRIPT = r"""
({ rowText, rowIdentity }) => {
  rowText = String(rowText || '').trim();
  rowIdentity = String(rowIdentity || '').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const slotPrefix = 'dom:slot-row:';
  if (!rowIdentity.startsWith(slotPrefix)) {
    return { found: false, reason: 'not_virtual_slot_identity', row_identity: rowIdentity };
  }
  const rowId = rowIdentity.slice(slotPrefix.length);
  const expectedSlots = [`cell-${rowId}_adgroup_name`, `cell-${rowId}_ad_name`];
  const nameCell = Array.from(document.querySelectorAll('[slot^="cell-"]'))
    .find((el) => expectedSlots.includes(el.getAttribute('slot') || ''));
  if (!nameCell) {
    return { found: false, reason: 'stable_slot_identity_not_found', row_identity: rowIdentity };
  }
  const nameText = normalize(nameCell.innerText || nameCell.textContent || '');
  if (rowText && !nameText.includes(rowText)) {
    return { found: false, reason: 'stable_slot_name_mismatch', row_identity: rowIdentity, row_text: nameText };
  }
  nameCell.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  const candidates = Array.from(nameCell.querySelectorAll('[role="link"],a,ks-link-1-1-1n,div,span'))
    .filter(visible)
    .filter((el) => normalize(el.innerText || el.textContent || '').includes(rowText));
  const target = candidates.sort((left, right) => {
    const leftRect = left.getBoundingClientRect();
    const rightRect = right.getBoundingClientRect();
    return leftRect.width * leftRect.height - rightRect.width * rightRect.height;
  })[0];
  if (!target) {
    return { found: false, reason: 'virtual_slot_name_hover_target_not_found', row_identity: rowIdentity };
  }
  const rect = target.getBoundingClientRect();
  return {
    found: true,
    target: 'virtual_slot_name_hover',
    row_identity: rowIdentity,
    slot: nameCell.getAttribute('slot') || '',
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
}
"""


_compiled._ADGROUP_SELECTION_STATE_SCRIPT = r"""
({ rowText, rowIdentity }) => {
  rowText = String(rowText || '').trim();
  rowIdentity = String(rowIdentity || '').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seenRoots = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seenRoots.has(current)) continue;
      seenRoots.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const checkedOf = (el) => {
    const visited = new Set();
    let current = el;
    for (let depth = 0; current && depth < 6 && !visited.has(current); depth += 1) {
      visited.add(current);
      if (typeof current.checked === 'boolean') return current.checked;
      const aria = normalize(current.getAttribute && current.getAttribute('aria-checked')).toLowerCase();
      if (aria === 'true') return true;
      if (aria === 'false') return false;
      const state = normalize(current.getAttribute && current.getAttribute('data-state')).toLowerCase();
      if (state === 'checked' || state === 'selected') return true;
      if (state === 'unchecked') return false;
      const classes = String(current.className || '').toLowerCase();
      if (/\b(is-)?(checked|selected)\b/.test(classes)) return true;
      current = current.parentElement || (current.getRootNode && current.getRootNode().host) || null;
    }
    return false;
  };
  const slotPrefix = 'dom:slot-row:';
  if (!rowIdentity.startsWith(slotPrefix)) {
    return { found: false, reason: 'not_virtual_slot_identity', row_identity: rowIdentity };
  }
  const targetRowId = rowIdentity.slice(slotPrefix.length);
  const nameSuffixes = ['_adgroup_name', '_ad_name'];
  const rowNames = [];
  for (const cell of Array.from(document.querySelectorAll('[slot^="cell-"]'))) {
    const slot = cell.getAttribute('slot') || '';
    const suffix = nameSuffixes.find((candidate) => slot.endsWith(candidate));
    if (!suffix) continue;
    const rowId = slot.slice(5, -suffix.length);
    if (!rowId || rowId.startsWith('fe_draft') || rowId.startsWith('summary') || rowId.startsWith('total')) continue;
    const descendants = Array.from(cell.querySelectorAll('[role="link"],a,ks-link-1-1-1n,div,span')).filter(visible);
    const anchor = descendants.sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      return leftRect.width * leftRect.height - rightRect.width * rightRect.height;
    })[0];
    if (!anchor) continue;
    const rect = anchor.getBoundingClientRect();
    rowNames.push({
      rowId,
      row_identity: `dom:slot-row:${rowId}`,
      text: normalize(cell.innerText || cell.textContent || ''),
      x: rect.left,
      centerY: rect.top + rect.height / 2,
    });
  }
  const targetRow = rowNames.find((row) => row.rowId === targetRowId);
  if (!targetRow) {
    return { found: false, reason: 'stable_slot_identity_not_found', row_identity: rowIdentity };
  }
  if (rowText && !targetRow.text.includes(rowText)) {
    return { found: false, reason: 'stable_slot_name_mismatch', row_identity: rowIdentity, row_text: targetRow.text };
  }

  const checkboxSelector = [
    'input[type="checkbox"]',
    '[role="checkbox"]',
    'ks-checkbox-1-1-1n',
    'ks-checkbox-1-1-1g',
    '[data-testid*="checkbox"]',
    '[class*="Checkbox"]',
    '[class*="checkbox"]',
  ].join(',');
  const rawCheckboxes = deepElements().filter((el) => {
    if (!el.matches || !el.matches(checkboxSelector) || !visible(el)) return false;
    if ((el.getAttribute('role') || '').toLowerCase() === 'switch') return false;
    const rect = el.getBoundingClientRect();
    return rect.width <= 48 && rect.height <= 48;
  });
  const checkboxByRect = new Map();
  for (const checkbox of rawCheckboxes) {
    const rect = checkbox.getBoundingClientRect();
    const key = `${Math.round(rect.left)}:${Math.round(rect.top)}:${Math.round(rect.width)}:${Math.round(rect.height)}`;
    if (!checkboxByRect.has(key)) checkboxByRect.set(key, checkbox);
  }
  const rowCheckboxes = [];
  for (const row of rowNames) {
    const matches = Array.from(checkboxByRect.values()).filter((checkbox) => {
      const rect = checkbox.getBoundingClientRect();
      const centerY = rect.top + rect.height / 2;
      return Math.abs(centerY - row.centerY) <= Math.max(14, rect.height / 2 + 4)
        && rect.left < row.x;
    });
    if (matches.length > 1) {
      const ranked = matches.sort((left, right) => {
        const leftRect = left.getBoundingClientRect();
        const rightRect = right.getBoundingClientRect();
        return leftRect.left - rightRect.left;
      });
      const leftmost = ranked[0].getBoundingClientRect();
      const tied = ranked.filter((el) => Math.abs(el.getBoundingClientRect().left - leftmost.left) < 2);
      if (tied.length !== 1) {
        if (row.rowId === targetRowId) {
          return { found: false, reason: 'row_checkbox_ambiguous', row_identity: row.row_identity, matches: matches.length };
        }
        continue;
      }
      matches.splice(0, matches.length, tied[0]);
    }
    if (matches.length !== 1) {
      if (row.rowId === targetRowId) {
        return { found: false, reason: 'row_checkbox_not_found', row_identity: row.row_identity, matches: matches.length };
      }
      continue;
    }
    const checkbox = matches[0];
    const rect = checkbox.getBoundingClientRect();
    rowCheckboxes.push({
      row_identity: row.row_identity,
      x: rect.left + rect.width / 2,
      y: rect.top + rect.height / 2,
      checked: checkedOf(checkbox),
    });
  }
  const target = rowCheckboxes.find((row) => row.row_identity === rowIdentity);
  if (!target) {
    return { found: false, reason: 'row_checkbox_not_found', row_identity: rowIdentity, matches: 0 };
  }
  const selectedRows = rowCheckboxes.filter((row) => row.checked);
  const badgeCandidates = deepElements()
    .map((el) => normalize(el.innerText || el.textContent || ''))
    .filter((text) => text.includes('广告组') && /已选\s*\d+\s*项/.test(text))
    .sort((left, right) => left.length - right.length);
  const badgeMatch = badgeCandidates[0] && badgeCandidates[0].match(/已选\s*(\d+)\s*项/);
  return {
    found: true,
    target,
    selected_rows: selectedRows,
    selected_count: selectedRows.length,
    badge_count: badgeMatch ? Number(badgeMatch[1]) : null,
  };
}
"""


_compiled._TOP_TOOLBAR_COPY_TARGET_SCRIPT = r"""
({ actionText }) => {
  actionText = String(actionText || '').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const disabled = (el) => {
    if (!el) return true;
    if (el.disabled === true) return true;
    const ariaDisabled = normalize(el.getAttribute && el.getAttribute('aria-disabled')).toLowerCase();
    if (ariaDisabled === 'true') return true;
    const classes = String(el.className || '').toLowerCase();
    return classes.includes('disabled') || classes.includes('is-disabled');
  };
  const label = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || ''
  );
  const clickableSelector = 'button,[role="button"],a,ks-button-1-1-1n,ks-button-1-1-1g,[class*="Button"],[class*="button"]';
  const labels = Array.from(document.querySelectorAll('*')).filter((el) => {
    if (!visible(el)) return false;
    if (el.closest('[role="dialog"],ks-dialog-1-1-1n,[class*="modal"],[class*="Modal"]')) return false;
    const rect = el.getBoundingClientRect();
    if (rect.top < 190 || rect.top > 330) return false;
    if (rect.left < Math.min(720, window.innerWidth * 0.42)) return false;
    const text = label(el);
    const testId = normalize(el.getAttribute && el.getAttribute('data-testid')).toLowerCase();
    return text === actionText || (text.includes(actionText) && testId.includes('duplicate'));
  });
  const candidates = [];
  const seen = new Set();
  for (const textEl of labels) {
    const button = textEl.matches && textEl.matches(clickableSelector)
      ? textEl
      : (textEl.closest ? textEl.closest(clickableSelector) : null) || textEl;
    if (!visible(button) || disabled(button) || seen.has(button)) continue;
    const rect = button.getBoundingClientRect();
    if (rect.top < 190 || rect.top > 330) continue;
    if (rect.left < Math.min(720, window.innerWidth * 0.42)) continue;
    if (rect.width > 180 || rect.height > 64) continue;
    const text = label(button);
    const testId = normalize(button.getAttribute && button.getAttribute('data-testid')).toLowerCase();
    if (text !== actionText && !testId.includes('duplicate')) continue;
    seen.add(button);
    candidates.push(button);
  }
  const byRect = new Map();
  for (const candidate of candidates) {
    const rect = candidate.getBoundingClientRect();
    const key = `${Math.round(rect.left)}:${Math.round(rect.top)}:${Math.round(rect.width)}:${Math.round(rect.height)}`;
    const existing = byRect.get(key);
    const testId = candidate.getAttribute('data-testid') || '';
    if (!existing || testId.includes('duplicate')) byRect.set(key, candidate);
  }
  const unique = Array.from(byRect.values());
  const ranked = unique.sort((left, right) => {
    const leftText = label(left);
    const rightText = label(right);
    const leftTestId = normalize(left.getAttribute && left.getAttribute('data-testid')).toLowerCase();
    const rightTestId = normalize(right.getAttribute && right.getAttribute('data-testid')).toLowerCase();
    const leftScore = (leftTestId.includes('duplicate') ? 0 : 10) + (leftText === actionText ? 0 : 2);
    const rightScore = (rightTestId.includes('duplicate') ? 0 : 10) + (rightText === actionText ? 0 : 2);
    if (leftScore !== rightScore) return leftScore - rightScore;
    return left.getBoundingClientRect().left - right.getBoundingClientRect().left;
  });
  const narrowed = ranked.length ? [ranked[0]] : [];
  if (narrowed.length !== 1) {
    return {
      found: false,
      reason: unique.length ? 'top_toolbar_copy_ambiguous' : 'top_toolbar_copy_not_found',
      matches: unique.length,
      candidates: unique.slice(0, 8).map((el) => {
        const rect = el.getBoundingClientRect();
        return {
          text: label(el),
          test_id: el.getAttribute('data-testid') || '',
          x: rect.left + rect.width / 2,
          y: rect.top + rect.height / 2,
          left: rect.left,
          top: rect.top,
          width: rect.width,
          height: rect.height,
        };
      }),
    };
  }
  const target = narrowed[0];
  const rect = target.getBoundingClientRect();
  return {
    found: true,
    target: 'top_toolbar_copy',
    text: label(target),
    test_id: target.getAttribute('data-testid') || '',
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
    left: rect.left,
    top: rect.top,
    width: rect.width,
    height: rect.height,
  };
}
"""


_ORIGINAL_BUILD_VIRTUAL_TABLE_ROWS = _compiled._build_virtual_table_rows
_ORIGINAL_EXTRACT_TABLE_ROWS = _compiled.TikTokAdsWorkflow._extract_table_rows
_ORIGINAL_READ_CAMPAIGNS = _compiled.TikTokAdsWorkflow._read_campaigns
_ORIGINAL_READ_ADS = _compiled.TikTokAdsWorkflow._read_ads
_ORIGINAL_CLOSE_AD = _compiled.TikTokAdsWorkflow._close_ad
_ORIGINAL_HANDLE_ADS = _compiled.TikTokAdsWorkflow._handle_ads
_ORIGINAL_COPY_AND_PUBLISH_ADGROUP = _compiled.TikTokAdsWorkflow._copy_and_publish_adgroup
_ORIGINAL_CONFIRM_ADGROUP_COPY_MODAL = _compiled.TikTokAdsWorkflow._confirm_adgroup_copy_modal
_ORIGINAL_PUBLISH_COPIED_ADGROUP = _compiled.TikTokAdsWorkflow._publish_copied_adgroup
_ORIGINAL_SET_COPIED_ADGROUP_START_NOW = _compiled.TikTokAdsWorkflow._set_copied_adgroup_start_now

_compiled._SET_START_TIME_NOW_SCRIPT = r"""
({ nowText, okText }) => {
  nowText = String(nowText || '此刻');
  okText = String(okText || '确定');
  const steps = [];
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seenRoots = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seenRoots.has(current)) continue;
      seenRoots.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') ||
    el.getAttribute('placeholder') || el.getAttribute('value') || ''
  );
  const all = () => deepElements()
    .filter(visible)
    .filter((el) => {
      const rect = el.getBoundingClientRect();
      return rect.top > 60 && rect.top < window.innerHeight - 20;
    });
  const scheduleSectionLabels = ['预算和排期', '预算与排期', '广告组排期', '投放时间', 'Budget and schedule', 'Budget & schedule'];
  const scroll_schedule_section_into_view = () => {
    const target = deepElements()
      .filter(visible)
      .find((el) => {
        const text = textOf(el);
        return scheduleSectionLabels.some((label) => text.includes(label));
      });
    if (!target) return false;
    target.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    steps.push('scroll_schedule_section_into_view');
    return true;
  };
  const clickEl = (el, label) => {
    if (!el) return false;
    const target = el.closest(
      'button,[role="button"],input,textarea,[class*="Picker"],[class*="picker"],[class*="Input"],[class*="input"],[class*="Select"],[class*="select"],[class*="Date"],[class*="date"]'
    ) || el;
    if (!visible(target)) return false;
    target.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    target.click();
    steps.push(label);
    return true;
  };
  const currentNow = () => all()
    .filter((el) => /^(BUTTON|SPAN|DIV|LI)$/i.test(el.tagName || '') || (el.getAttribute('role') || '').toLowerCase() === 'button')
    .sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      return (leftRect.width * leftRect.height) - (rightRect.width * rightRect.height);
    })
    .find((el) => textOf(el).includes(nowText) || textOf(el).includes('立即'));

  scroll_schedule_section_into_view();
  const nowButtonAlreadyVisible = currentNow();
  if (!nowButtonAlreadyVisible) {
    const startLabels = ['计划开始时间', '开始时间', '投放时间', '广告组排期', '排期', '开始日期'];
    const controlSelector = [
      'input',
      'textarea',
      '[role="combobox"]',
      '[role="button"]',
      '[class*="Picker"]',
      '[class*="picker"]',
      '[class*="Input"]',
      '[class*="input"]',
      '[class*="Date"]',
      '[class*="date"]',
      '[class*="Select"]',
      '[class*="select"]',
    ].join(',');
    const controls = all()
      .filter((el) => el.matches && el.matches(controlSelector))
      .filter((el) => {
        const text = textOf(el);
        if (text.includes('结束') || text.includes('End')) return false;
        const rect = el.getBoundingClientRect();
        return rect.width >= 40 && rect.height >= 18;
      });
    const labels = all()
      .filter((el) => {
        const text = textOf(el);
        return startLabels.some((label) => text.includes(label)) && !text.includes('结束');
      })
      .sort((left, right) => {
        const leftRect = left.getBoundingClientRect();
        const rightRect = right.getBoundingClientRect();
        return (leftRect.width * leftRect.height) - (rightRect.width * rightRect.height);
      });
    const matchingControls = [];
    for (const label of labels) {
      const labelRect = label.getBoundingClientRect();
      for (const control of controls) {
        const rect = control.getBoundingClientRect();
        const verticalNear = rect.top >= labelRect.top - 32 && rect.top <= labelRect.bottom + 180;
        const rightOrBelow = rect.left >= labelRect.left - 20 || rect.top >= labelRect.bottom - 8;
        if (verticalNear && rightOrBelow) matchingControls.push({ label, control });
      }
    }
    const directControl = controls.find((el) => {
      const text = textOf(el);
      return startLabels.some((label) => text.includes(label)) && !text.includes('结束');
    }) || null;
    const target = (matchingControls[0] && matchingControls[0].control) || directControl;
    if (!clickEl(target, 'open_start_time_picker')) {
      return {
        done: false,
        reason: 'start_time_input_not_found',
        steps,
        labels: labels.slice(0, 8).map(textOf),
        controls: controls.slice(0, 12).map((el) => {
          const rect = el.getBoundingClientRect();
          return {
            text: textOf(el).slice(0, 80),
            tag: el.tagName || '',
            role: el.getAttribute('role') || '',
            class_name: String(el.className || '').slice(0, 80),
            top: rect.top,
            left: rect.left,
            width: rect.width,
            height: rect.height,
          };
        }),
      };
    }
  }
  const nowButton = currentNow();
  if (!clickEl(nowButton, 'click_now')) {
    return { done: false, reason: 'now_button_not_found', steps };
  }
  const okButton = all().find((el) => textOf(el).includes(okText));
  if (okButton) clickEl(okButton, 'click_ok');
  return { done: true, steps };
}
"""

_OPEN_ADGROUP_DRAFT_EDITOR_SCRIPT = r"""
({ adgroupName }) => {
  adgroupName = String(adgroupName || '').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seenRoots = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seenRoots.has(current)) continue;
      seenRoots.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('title') || el.getAttribute('aria-label') || ''
  );
  const clickable = (el, selectors) => el.closest(selectors) || el;
  const all = () => deepElements().filter(visible);
  const click = (el, label) => {
    if (!el) return null;
    const target = clickable(el, 'a,[role="link"],button,[role="button"],ks-link-1-1-1n,[class*="Link"],[class*="link"],[class*="Name"],[class*="name"],tr,[role="row"]');
    if (!visible(target)) return null;
    target.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    const rect = target.getBoundingClientRect();
    return {
      done: true,
      action: label,
      text: textOf(target),
      x: rect.left + rect.width / 2,
      y: rect.top + rect.height / 2,
    };
  };
  const nameCandidates = all()
    .filter((el) => textOf(el).includes(adgroupName))
    .sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      const leftLink = left.closest('a,[role="link"],ks-link-1-1-1n,[class*="Link"],[class*="link"]') ? 0 : 10;
      const rightLink = right.closest('a,[role="link"],ks-link-1-1-1n,[class*="Link"],[class*="link"]') ? 0 : 10;
      if (leftLink !== rightLink) return leftLink - rightLink;
      return (leftRect.width * leftRect.height) - (rightRect.width * rightRect.height);
    });
  const nameCandidate = nameCandidates[0];
  if (nameCandidate) {
    const linkTarget = nameCandidate.closest('a,[role="link"],ks-link-1-1-1n,[class*="Link"],[class*="link"]');
    if (linkTarget && visible(linkTarget)) {
      const rect = linkTarget.getBoundingClientRect();
      return {
        done: true,
        action: 'open_copied_draft_adgroup',
        text: textOf(linkTarget),
        x: rect.left + rect.width / 2,
        y: rect.top + rect.height / 2,
      };
    }
    const rect = nameCandidate.getBoundingClientRect();
    const table = nameCandidate.closest('[data-testid="campaign-list-main-table"],ks-virtual-table-1-1-1n,[class*="KsTable"]');
    const tableRect = table ? table.getBoundingClientRect() : null;
    const checkboxX = tableRect ? tableRect.left + 26 : Math.max(4, rect.left - 136);
    return {
      done: false,
      action: 'select_copied_draft_adgroup',
      text: textOf(nameCandidate),
      x: checkboxX,
      y: rect.top + Math.min(10, rect.height / 2),
      name_x: rect.left + rect.width / 2,
      name_y: rect.top + rect.height / 2,
    };
  }

  const draftCandidates = all()
    .filter((el) => {
      const text = textOf(el);
      return text.includes('广告组草稿') || (text.includes('草稿') && text.includes('广告组'));
    })
    .sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      return (leftRect.width * leftRect.height) - (rightRect.width * rightRect.height);
    });
  if (draftCandidates[0]) {
    const rect = draftCandidates[0].getBoundingClientRect();
    const x = Math.max(4, rect.left - 24);
    const y = rect.top + rect.height / 2;
    const pointTarget = document.elementFromPoint(x, y);
    const target = pointTarget && (pointTarget.closest('button,[role="button"],svg,path,span,div') || pointTarget);
    if (target && visible(target)) {
      return {
        done: false,
        action: 'expand_adgroup_drafts',
        text: textOf(draftCandidates[0]),
        x,
        y,
        expanded: true,
        target_text: textOf(target),
      };
    }
  }
  return {
    done: false,
    reason: 'copied_draft_adgroup_not_found',
    adgroup_name: adgroupName,
    draft_matches: draftCandidates.length,
    visible_texts: all().map(textOf).filter(Boolean).slice(0, 20),
  };
}
"""

_COPIED_DRAFT_EDITOR_ACTION_SCRIPT = r"""
({ actionTexts }) => {
  const texts = Array.isArray(actionTexts) ? actionTexts.map((value) => String(value || '').trim()).filter(Boolean) : [];
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('title') || el.getAttribute('aria-label') || ''
  );
  const all = Array.from(document.querySelectorAll('*')).filter(visible);
  const blocked = /删除|导出|导入|复制|关闭|启用|查看报告|快捷键|Delete|Export|Import|Copy|Close|Enable|Report/i;
  const candidates = all
    .map((el) => {
      const text = textOf(el);
      const target = el.closest('button,[role="button"],ks-button-1-1-1n,[data-testid],a,[role="link"]') || el;
      const targetText = textOf(target) || text;
      return { el, target, text: targetText };
    })
    .filter((item) => {
      if (!visible(item.target) || !item.text || blocked.test(item.text)) return false;
      return texts.some((text) => item.text.includes(text));
    })
    .sort((left, right) => {
      const leftRect = left.target.getBoundingClientRect();
      const rightRect = right.target.getBoundingClientRect();
      const leftPreferred = left.target.matches('button,[role="button"],ks-button-1-1-1n,[data-testid]') ? 0 : 10;
      const rightPreferred = right.target.matches('button,[role="button"],ks-button-1-1-1n,[data-testid]') ? 0 : 10;
      if (leftPreferred !== rightPreferred) return leftPreferred - rightPreferred;
      if (leftRect.top !== rightRect.top) return leftRect.top - rightRect.top;
      return rightRect.left - leftRect.left;
    });
  if (!candidates[0]) {
    return {
      found: false,
      reason: 'copied_draft_editor_action_not_found',
      visible_actions: all
        .map((el) => textOf(el))
        .filter((text) => /编辑|继续|发布|删除|更多|Edit|Continue|Publish|Delete|More/i.test(text))
        .slice(0, 40),
    };
  }
  const rect = candidates[0].target.getBoundingClientRect();
  return {
    found: true,
    target: candidates[0].target.tagName.toLowerCase(),
    text: candidates[0].text,
    test_id: candidates[0].target.getAttribute('data-testid') || '',
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
}
"""

_COPIED_ADGROUP_EDITOR_READY_SCRIPT = r"""
() => {
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const bodyText = normalize(document.body && (document.body.innerText || document.body.textContent) || '');
  const url = String(window.location.href || '');
  const ready = (
    /\/create|\/edit|campaign\/create|adgroup\/create|adgroup\/edit/i.test(url)
    || bodyText.includes('\u5f00\u59cb\u65f6\u95f4')
    || bodyText.includes('\u6392\u671f')
  ) && (
    bodyText.includes('\u5168\u90e8\u53d1\u5e03')
    || bodyText.includes('\u53d1\u5e03')
    || bodyText.includes('\u6b64\u523b')
    || bodyText.includes('\u5f00\u59cb\u65f6\u95f4')
  );
  return { ready, url };
}
"""


def _slot_entity_fields(columns: list[str]) -> tuple[str, str, str] | None:
    if "\u63a8\u5e7f\u7cfb\u5217 ID" in columns:
        return "campaign_name", "campaign_status", "\u63a8\u5e7f\u7cfb\u5217 ID"
    if "\u5e7f\u544a\u7ec4 ID" in columns:
        return "adgroup_name", "adgroup_status", "\u5e7f\u544a\u7ec4 ID"
    if "\u5e7f\u544a ID" in columns:
        return "creative_name", "creative_status", "\u5e7f\u544a ID"
    return None


def _build_slot_table_rows(snapshot: Any, columns: list[str]) -> list[dict[str, Any]]:
    if not isinstance(snapshot, dict):
        return []
    entity = _slot_entity_fields(columns)
    if entity is None:
        return []
    name_field, status_field, id_column = entity
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for cell in snapshot.get("slot_cells") or []:
        if not isinstance(cell, dict):
            continue
        row_id = str(cell.get("row_id") or "").strip()
        field = str(cell.get("field") or "").strip()
        if not row_id or not field:
            continue
        grouped.setdefault(row_id, {})[field] = cell

    rows: list[dict[str, Any]] = []
    for row_id, fields in grouped.items():
        lowered_id = row_id.lower()
        if lowered_id.startswith("fe_draft") or lowered_id.startswith("summary") or lowered_id.startswith("total"):
            continue
        name_cell = fields.get(name_field) or (
            fields.get("ad_name") if name_field in {"adgroup_name", "creative_name"} else None
        ) or {}
        name = str(name_cell.get("text") or "").strip()
        if not name:
            continue
        mapped: dict[str, str] = {
            "\u540d\u79f0": name,
            id_column: f"dom:slot-row:{row_id}",
        }
        status_cell = fields.get(status_field) or (
            fields.get("ad_status") if status_field in {"adgroup_status", "creative_status"} else None
        ) or {}
        status = str(status_cell.get("text") or "").strip()
        if status and "\u72b6\u6001" in columns:
            mapped["\u72b6\u6001"] = status
        cost = str(fields.get("stat_cost", {}).get("text") or "").strip()
        if cost and "\u6d88\u8017" in columns:
            mapped["\u6d88\u8017"] = cost
        paid_follows = str(fields.get("ad_net_follow", {}).get("text") or "").strip()
        if paid_follows and "\u4ed8\u8d39\u5173\u6ce8\u6570" in columns:
            mapped["\u4ed8\u8d39\u5173\u6ce8\u6570"] = paid_follows
        if "11000\u7c89\u6210\u672c" in columns:
            metric_fields = sorted(field for field in fields if field.startswith("custom_metric_"))
            if metric_fields:
                metric = str(fields[metric_fields[0]].get("text") or "").strip()
                if metric:
                    mapped["11000\u7c89\u6210\u672c"] = metric
        switch_cell = fields.get("switch") or {}
        switch_on = switch_cell.get("checked")
        if switch_on not in {True, False}:
            switch_on = None
        ordered_values = [mapped.get(column, "") for column in columns]
        lines = [value for value in ordered_values if value]
        y_values = [
            float(cell.get("y"))
            for cell in fields.values()
            if isinstance(cell.get("y"), (int, float))
        ]
        rows.append(
            {
                "row_index": 0,
                "text": " ".join(lines),
                "lines": lines,
                "columns": mapped,
                "name_link_text": name,
                "stable_row_id": f"dom:slot-row:{row_id}",
                "identity_source": "virtual_slot",
                "switch_on": switch_on,
                "_slot_y": min(y_values, default=float("inf")),
            }
        )
    rows.sort(key=lambda row: (row["_slot_y"], row["stable_row_id"]))
    for index, row in enumerate(rows):
        row["row_index"] = index
        row.pop("_slot_y", None)
    return rows


def _build_virtual_table_rows_with_slots(snapshot: Any, columns: list[str]) -> list[dict[str, Any]]:
    slot_rows = _build_slot_table_rows(snapshot, columns)
    if slot_rows:
        return slot_rows
    return _ORIGINAL_BUILD_VIRTUAL_TABLE_ROWS(snapshot, columns)


_compiled._build_virtual_table_rows = _build_virtual_table_rows_with_slots


def _is_stable_dom_identity(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("dom:") and len(value) > 4


def _is_original_adgroup_name(name: str) -> bool:
    normalized = " ".join(str(name or "").split())
    return bool(normalized) and "\u526f\u672c" not in normalized


def _freeze_original_adgroups(adgroups: list[Any]) -> list[Any]:
    frozen: list[Any] = []
    seen: set[str] = set()
    for adgroup in adgroups:
        if not _is_original_adgroup_name(str(getattr(adgroup, "name", "") or "")):
            continue
        identity = str(
            getattr(adgroup, "adgroup_id", "")
            or getattr(adgroup, "key", "")
            or ""
        ).strip()
        if not identity or identity in seen:
            continue
        seen.add(identity)
        frozen.append(adgroup)
    return frozen


def _extract_table_rows_with_stable_ad_ids(self: Any, page: Any, columns: list[str]) -> list[dict[str, Any]]:
    rows = _ORIGINAL_EXTRACT_TABLE_ROWS(self, page, columns)
    slot_rows = [
        row
        for row in rows
        if isinstance(row, dict) and row.get("identity_source") == "virtual_slot"
    ]
    if slot_rows:
        signature = (tuple(columns), tuple(str(row.get("stable_row_id") or "") for row in slot_rows))
        if signature != getattr(self, "_last_virtual_slot_log_signature", None):
            self._last_virtual_slot_log_signature = signature
            if getattr(self, "logger", None) is not None:
                self.logger.event(
                    "virtual_slot_rows_detected",
                    columns=columns,
                    row_count=len(slot_rows),
                    stable_ids=[row.get("stable_row_id") for row in slot_rows],
                    paid_follow_values=[
                        row.get("columns", {}).get("\u4ed8\u8d39\u5173\u6ce8\u6570")
                        for row in slot_rows
                        if "\u4ed8\u8d39\u5173\u6ce8\u6570" in columns
                    ],
                )
        if "\u63a8\u5e7f\u7cfb\u5217 ID" in columns and "\u540d\u79f0" in columns:
            self._last_campaign_slot_rows = [dict(row) for row in slot_rows]
    if "\u5e7f\u544a ID" not in columns:
        return rows
    for row in rows:
        if not isinstance(row, dict):
            continue
        stable_id = str(row.get("stable_row_id") or "").strip()
        if not _is_stable_dom_identity(stable_id):
            continue
        mapped = row.get("columns")
        if not isinstance(mapped, dict):
            mapped = {}
            row["columns"] = mapped
        if not str(mapped.get("\u5e7f\u544a ID") or "").strip():
            mapped["\u5e7f\u544a ID"] = stable_id
    return rows


def _campaigns_from_cached_slot_rows(self: Any) -> list[Any]:
    rows = getattr(self, "_last_campaign_slot_rows", None) or []
    if not isinstance(rows, list):
        return []
    campaigns = []
    for index, raw in enumerate(rows):
        if not isinstance(raw, dict):
            continue
        columns = raw.get("columns") or {}
        if not isinstance(columns, dict):
            columns = {}
        name = _compiled._clean_row_name(
            _compiled._first_non_empty(
                columns.get("\u540d\u79f0"),
                _compiled._guess_name(raw),
            )
        )
        if not name:
            continue
        campaigns.append(
            _compiled.CampaignRow(
                name,
                _compiled._first_non_empty(
                    columns.get("\u72b6\u6001"),
                    _compiled._find_status(str(raw.get("text") or "")),
                ),
                raw.get("switch_on"),
                index,
                _compiled._first_non_empty(columns.get("\u63a8\u5e7f\u7cfb\u5217 ID"), None),
                _compiled._parse_int_count(columns.get("\u4ed8\u8d39\u5173\u6ce8\u6570")),
            )
        )
    if campaigns and getattr(self, "logger", None) is not None:
        self.logger.event(
            "campaign_slot_rows_fallback_used",
            row_count=len(campaigns),
            stable_ids=[
                getattr(campaign, "campaign_id", None)
                for campaign in campaigns
            ],
        )
    return campaigns


def _read_campaigns_with_cached_slot_rows(self: Any, page: Any) -> list[Any]:
    campaigns = _ORIGINAL_READ_CAMPAIGNS(self, page)
    if campaigns:
        return campaigns
    return _campaigns_from_cached_slot_rows(self)


def _migrate_legacy_ad_checkpoint_scope(
    state: Any,
    campaign: Any,
    adgroup: Any,
    logger: Any,
) -> int:
    prefix = f"{campaign.key}|{adgroup.key}|"
    legacy_keys = {
        key
        for key, record in state.ad_records.items()
        if key.startswith(prefix)
        and isinstance(record, dict)
        and not str(record.get("ad_id") or "").strip()
    }
    if not legacy_keys:
        return 0
    checked_removed = len(state.checked_ads.intersection(legacy_keys))
    closed_removed = len(state.closed_ads.intersection(legacy_keys))
    state.checked_ads.difference_update(legacy_keys)
    state.closed_ads.difference_update(legacy_keys)
    state.seen_ads.difference_update(legacy_keys)
    for key in legacy_keys:
        state.ad_records.pop(key, None)
    state.initial_ads_checked = max(0, state.initial_ads_checked - checked_removed)
    state.initial_ads_closed = max(0, state.initial_ads_closed - closed_removed)
    state.persist()
    if logger is not None:
        logger.event(
            "checkpoint_identity_scope_migrated",
            round_id=state.round_id,
            campaign_name=campaign.name,
            adgroup_name=adgroup.name,
            removed_records=len(legacy_keys),
            removed_checked=checked_removed,
            removed_closed=closed_removed,
        )
    return len(legacy_keys)


def _read_ads_with_stable_identity(self: Any, page: Any) -> list[Any]:
    ads = _ORIGINAL_READ_ADS(self, page)
    result = []
    seen_stable_ids: set[str] = set()
    for ad in ads:
        if _is_stable_dom_identity(ad.ad_id):
            if ad.ad_id in seen_stable_ids:
                continue
            seen_stable_ids.add(ad.ad_id)
        result.append(ad)
    migration_context = getattr(self, "_active_ad_checkpoint_migration", None)
    if migration_context and any(str(ad.ad_id).startswith("dom:slot-row:") for ad in result):
        state, campaign, adgroup = migration_context
        scope_key = f"{campaign.key}|{adgroup.key}"
        migrated_scopes = getattr(self, "_migrated_slot_identity_scopes", set())
        if scope_key not in migrated_scopes:
            _migrate_legacy_ad_checkpoint_scope(state, campaign, adgroup, getattr(self, "logger", None))
            migrated_scopes.add(scope_key)
            self._migrated_slot_identity_scopes = migrated_scopes
    return result


def _active_ad_row_identity(self: Any) -> str:
    value = getattr(self, "_active_ad_row_identity", "")
    return value if _is_stable_dom_identity(value) else ""


def _click_row_switch_with_stable_identity(self: Any, page: Any, row_name: str) -> None:
    result = None
    row_identity = _active_ad_row_identity(self)
    for attempt in range(1, 4):
        result = page.evaluate(
            _compiled._CLICK_ROW_SWITCH_SCRIPT,
            {"rowText": row_name, "rowIdentity": row_identity},
        )
        if not isinstance(result, dict) or not result.get("scrolled"):
            break
        self.logger.event(
            "ad_switch_scrolled_into_view",
            ad_name=row_name,
            attempt=attempt,
            state=result.get("state"),
            target=result.get("target"),
        )
        try:
            page.wait_for_timeout(200)
        except Exception:
            pass
    if not isinstance(result, dict) or not result.get("found"):
        reason = result.get("reason") if isinstance(result, dict) else "invalid_result"
        raise _compiled.WorkflowPauseError(f"\u627e\u4e0d\u5230\u5e7f\u544a\u884c\u5f00\u5173: {row_name} ({reason})")
    if result.get("state") == "off":
        raise _compiled.WorkflowPauseError(f"\u5e7f\u544a\u5f00\u5173\u5df2\u7ecf\u5173\u95ed\uff0c\u53d6\u6d88\u91cd\u590d\u70b9\u51fb: {row_name}")
    try:
        x = float(result["x"])
        y = float(result["y"])
    except (KeyError, TypeError, ValueError) as exc:
        raise _compiled.WorkflowPauseError(f"\u65e0\u6cd5\u53d6\u5f97\u5e7f\u544a\u884c\u5f00\u5173\u5750\u6807: {row_name}") from exc
    page.mouse.click(x, y)
    self.logger.event(
        "ad_switch_clicked",
        ad_name=row_name,
        state=result.get("state"),
        target=result.get("target"),
        x=x,
        y=y,
    )


def _try_click_optional_confirm_once(
    self: Any,
    page: Any,
    *,
    source: str,
    attempt: int,
    waited_ms: int,
) -> bool:
    texts = [str(text) for text in (self.workflow_config.get("confirm_texts") or ["确认", "确定", "关闭", "暂停"])]
    try:
        result = page.evaluate(_compiled._FIND_CONFIRM_BUTTON_SCRIPT, {"texts": texts})
    except Exception:
        return False
    if not isinstance(result, dict) or not result.get("found"):
        return False
    if str(result.get("text") or "").strip() not in texts:
        return False
    try:
        x = float(result["x"])
        y = float(result["y"])
    except (KeyError, TypeError, ValueError):
        return False
    page.mouse.click(x, y)
    self.logger.event(
        "ad_close_confirm_clicked",
        text=result.get("text"),
        target=result.get("target"),
        x=x,
        y=y,
        attempt=attempt,
        waited_ms=waited_ms,
        source=source,
    )
    return True


def _confirm_ad_closed_with_stable_identity(self: Any, page: Any, ad_name: str) -> str:
    last_state = "unknown"
    last_evidence = None
    row_identity = _active_ad_row_identity(self)
    page_url = str(getattr(page, "url", "") or "")
    running_filter_active = "creative_status" in page_url and "delivery_ok" in page_url
    consecutive_missing = 0
    confirm_clicked_during_verification = False
    timeout_seconds = max(
        1.0,
        min(
            60.0,
            float(self.workflow_config.get("ad_close_verification_timeout_seconds", 12)),
        ),
    )
    poll_ms = max(
        200,
        min(
            2000,
            int(self.workflow_config.get("ad_close_verification_poll_ms", 500)),
        ),
    )
    max_attempts = max(1, int((timeout_seconds * 1000 + poll_ms - 1) // poll_ms))
    self.logger.event(
        "ad_switch_close_verification_started",
        ad_name=ad_name,
        ad_identity=row_identity,
        timeout_seconds=timeout_seconds,
        poll_ms=poll_ms,
        max_attempts=max_attempts,
    )
    for attempt in range(1, max_attempts + 1):
        try:
            result = page.evaluate(
                _compiled._CLICK_ROW_SWITCH_SCRIPT,
                {"rowText": ad_name, "rowIdentity": row_identity},
            )
        except Exception as exc:
            if attempt == max_attempts:
                raise _compiled.WorkflowPauseError(f"\u65e0\u6cd5\u786e\u8ba4\u5e7f\u544a\u5f00\u5173\u5df2\u5173\u95ed: {ad_name}: {exc}") from exc
            result = None
        if isinstance(result, dict) and result.get("found"):
            consecutive_missing = 0
            last_state = str(result.get("state") or "unknown")
            last_evidence = result.get("evidence")
            if last_state == "off":
                self.logger.event(
                    "ad_switch_close_verified",
                    ad_name=ad_name,
                    attempt=attempt,
                    state=last_state,
                )
                return "verified"
            if (
                last_state == "on"
                and not confirm_clicked_during_verification
                and hasattr(page, "mouse")
            ):
                confirm_clicked_during_verification = _try_click_optional_confirm_once(
                    self,
                    page,
                    source="close_verification",
                    attempt=attempt,
                    waited_ms=(attempt - 1) * poll_ms,
                )
                if confirm_clicked_during_verification:
                    last_state = "unknown"
                    last_evidence = {"confirm_clicked_during_verification": True}
        elif isinstance(result, dict):
            reason = str(result.get("reason") or "")
            stable_row_missing = reason in {
                "stable_identity_not_found",
                "stable_slot_identity_not_found",
            }
            if row_identity and running_filter_active and stable_row_missing:
                consecutive_missing += 1
                last_state = "unknown"
                last_evidence = result
                if consecutive_missing >= 3:
                    self.logger.event(
                        "ad_switch_close_verified_by_row_disappearance",
                        ad_name=ad_name,
                        ad_identity=row_identity,
                        attempt=attempt,
                        missing_probes=consecutive_missing,
                        filter="creative_status=delivery_ok",
                    )
                    return "verified"
            else:
                consecutive_missing = 0
        if attempt < max_attempts:
            try:
                page.wait_for_timeout(poll_ms)
            except Exception:
                pass
    if last_state == "on":
        self.logger.event(
            "ad_switch_close_still_on",
            ad_name=ad_name,
            state=last_state,
            evidence=last_evidence,
            attempts=max_attempts,
            waited_seconds=timeout_seconds,
            retry_click_blocked=True,
        )
        raise _compiled.WorkflowPauseError(
            f"\u9996\u6b21\u771f\u5b9e\u70b9\u51fb\u540e\u7b49\u5f85 {timeout_seconds:g} \u79d2\uff0c"
            f"\u5e7f\u544a\u5f00\u5173\u4ecd\u4e3a\u5f00\u542f\u72b6\u6001\uff0c\u5df2\u7981\u6b62\u91cd\u590d\u70b9\u51fb: {ad_name}"
        )
    self.logger.event(
        "ad_switch_close_pending_verification",
        ad_name=ad_name,
        state=last_state,
        evidence=last_evidence,
        reason="\u81ea\u5b9a\u4e49\u5f00\u5173\u672a\u66b4\u9732\u53ef\u8bfb\u53d6\u72b6\u6001\uff0c\u5df2\u771f\u5b9e\u70b9\u51fb\u4e14\u7981\u6b62\u91cd\u590d\u70b9\u51fb",
    )
    return "pending"


def _click_optional_confirm_with_polling(self: Any, page: Any) -> None:
    wait_seconds = max(
        0.2,
        min(10.0, float(self.workflow_config.get("ad_close_confirm_wait_seconds", 3))),
    )
    poll_ms = max(
        100,
        min(1000, int(self.workflow_config.get("ad_close_confirm_poll_ms", 200))),
    )
    max_attempts = max(1, (int(wait_seconds * 1000) + poll_ms - 1) // poll_ms)
    for attempt in range(1, max_attempts + 1):
        try:
            page.wait_for_timeout(poll_ms)
        except Exception:
            continue
        if _try_click_optional_confirm_once(
            self,
            page,
            source="post_switch",
            attempt=attempt,
            waited_ms=attempt * poll_ms,
        ):
            return


def _close_ad_with_stable_identity(self: Any, page: Any, state: Any, campaign: Any, adgroup: Any, ad: Any) -> Any:
    had_previous = hasattr(self, "_active_ad_row_identity")
    previous = getattr(self, "_active_ad_row_identity", "")
    self._active_ad_row_identity = ad.ad_id if _is_stable_dom_identity(ad.ad_id) else ""
    try:
        return _ORIGINAL_CLOSE_AD(self, page, state, campaign, adgroup, ad)
    finally:
        if had_previous:
            self._active_ad_row_identity = previous
        else:
            try:
                del self._active_ad_row_identity
            except AttributeError:
                pass


def _detect_tiktok_language(page: Any) -> dict[str, Any]:
    try:
        result = page.evaluate(_DETECT_TIKTOK_LANGUAGE_SCRIPT)
    except Exception as exc:
        return {"is_chinese": False, "error": str(exc), "language": "", "matched_markers": []}
    return result if isinstance(result, dict) else {"is_chinese": False, "raw": result}


def _language_switch_detected_login_page(page: Any, detection: dict[str, Any]) -> bool:
    try:
        current_url = str(getattr(page, "url", "") or "").lower()
    except Exception:
        current_url = ""
    if any(token in current_url for token in ("login", "signin", "sign-in", "passport", "verify", "captcha")):
        return True
    body_sample = str(detection.get("body_sample") or "").lower()
    markers = " ".join(str(marker) for marker in detection.get("matched_markers") or []).lower()
    text = f"{body_sample} {markers}"
    return any(
        token in text
        for token in (
            "log in to your tiktok",
            "tiktok for business account",
            "forgot password",
            "sign in",
            "scan qr code",
            "captcha",
            "verification",
            "login",
        )
    )


def _raise_language_switch_login_required(page: Any, detection: dict[str, Any]) -> None:
    try:
        current_url = str(getattr(page, "url", "") or "")
    except Exception:
        current_url = ""
    raise _compiled.WorkflowPauseError(
        f"当前页面不是 ads.tiktok.com: language switch reached login page: {current_url}; detection={detection!r}"
    )


def _reopen_target_after_language_switch(page: Any, target_url: str) -> None:
    goto = getattr(page, "goto", None)
    if not callable(goto):
        return
    try:
        goto(target_url, wait_until="domcontentloaded", timeout=1000)
    except Exception:
        try:
            goto(target_url, wait_until="domcontentloaded")
        except Exception:
            pass


def _wait_for_language_switch_page_stable(self: Any, page: Any) -> None:
    wait_ms = max(
        200,
        min(5000, int(self.workflow_config.get("language_switch_stable_poll_ms", 800))),
    )
    attempts = max(
        1,
        min(12, int(self.workflow_config.get("language_switch_stable_attempts", 6))),
    )
    _wait_for_navigation_recovery(page, timeout_ms=3000, wait_ms=wait_ms)
    stable_hits = 0
    last_sample = ""
    last_detection: Any = None
    for attempt in range(1, attempts + 1):
        try:
            detection = _detect_tiktok_language(page)
        except Exception as exc:
            if not _is_navigation_context_loss(exc):
                last_detection = {"error": str(exc)}
                break
            last_detection = {"error": str(exc), "navigation_context_lost": True}
            _wait_for_navigation_recovery(page, timeout_ms=3000, wait_ms=wait_ms)
            continue
        last_detection = detection
        if _language_switch_detected_login_page(page, detection):
            self.logger.event(
                "tiktok_language_switch_login_required",
                current_url=str(getattr(page, "url", "") or ""),
                detection=detection,
            )
            _raise_language_switch_login_required(page, detection)
        sample = str(detection.get("body_sample") or "")
        if bool(detection.get("is_chinese")):
            stable_hits = stable_hits + 1 if sample == last_sample else 1
            last_sample = sample
            if stable_hits >= 2:
                self.logger.event(
                    "tiktok_language_page_stable",
                    attempt=attempt,
                    language=detection.get("language", ""),
                    matched_markers=detection.get("matched_markers", []),
                )
                return
        else:
            stable_hits = 0
            last_sample = sample
        try:
            page.wait_for_timeout(wait_ms)
        except Exception:
            pass
    self.logger.event(
        "tiktok_language_page_stability_timeout",
        attempts=attempts,
        detection=last_detection,
    )


def _click_language_launcher_coordinate(self: Any, page: Any, *, attempt: int, reason: str) -> bool:
    mouse = getattr(page, "mouse", None)
    click = getattr(mouse, "click", None)
    if not callable(click):
        return False
    x, y = _TIKTOK_LANGUAGE_LAUNCHER_COORDINATE
    try:
        click(x, y)
    except Exception as exc:
        self.logger.event(
            "tiktok_language_launcher_coordinate_click_failed",
            attempt=attempt,
            x=x,
            y=y,
            reason=reason,
            error=str(exc),
        )
        return False
    self.logger.event(
        "tiktok_language_launcher_coordinate_click",
        attempt=attempt,
        x=x,
        y=y,
        reason=reason,
    )
    return True


def _save_language_switch_failure_screenshot(self: Any, page: Any) -> str:
    screenshot = getattr(page, "screenshot", None)
    if not callable(screenshot):
        return ""
    try:
        directory = Path(getattr(self, "screenshot_dir", None) or "logs/screenshots")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"language_switch_failed_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
        screenshot(path=str(path), full_page=True)
        return str(path)
    except Exception as exc:
        self.logger.event("tiktok_language_switch_screenshot_failed", error=str(exc))
        return ""


_FORCE_TIKTOK_LANGUAGE_STORAGE_SCRIPT = r"""
() => {
  try {
    localStorage.setItem('i18nextLng', 'zh');
    localStorage.setItem('selected_lang', 'zh');
    return { forced: true };
  } catch (error) {
    return { forced: false, error: String(error && error.message || error) };
  }
}
"""


def _force_tiktok_language_storage(self: Any, page: Any, target_url: str) -> dict[str, Any]:
    result: dict[str, Any] = {"cookies": False, "context_init_script": False, "init_script": False, "storage": False}
    context = getattr(page, "context", None)
    add_cookies = getattr(context, "add_cookies", None)
    if callable(add_cookies):
        try:
            expires_at = int(time.time()) + 365 * 24 * 60 * 60
            add_cookies(
                [
                    {
                        "name": "lang_type",
                        "value": "zh",
                        "domain": "ads.tiktok.com",
                        "path": "/",
                        "expires": expires_at,
                    },
                    {
                        "name": "i18next",
                        "value": "zh",
                        "domain": "ads.tiktok.com",
                        "path": "/",
                        "expires": expires_at,
                    },
                ]
            )
            result["cookies"] = True
        except Exception as exc:
            result["cookie_error"] = str(exc)
    language_init_script = "localStorage.setItem('i18nextLng','zh'); localStorage.setItem('selected_lang','zh');"
    context_add_init_script = getattr(context, "add_init_script", None)
    if callable(context_add_init_script):
        try:
            context_add_init_script(language_init_script)
            result["context_init_script"] = True
        except Exception as exc:
            result["context_init_script_error"] = str(exc)
    add_init_script = getattr(page, "add_init_script", None)
    if callable(add_init_script):
        try:
            add_init_script(language_init_script)
            result["init_script"] = True
        except Exception as exc:
            result["init_script_error"] = str(exc)
    try:
        storage_result = page.evaluate(_FORCE_TIKTOK_LANGUAGE_STORAGE_SCRIPT)
        result["storage"] = bool(isinstance(storage_result, dict) and storage_result.get("forced"))
        if isinstance(storage_result, dict) and storage_result.get("error"):
            result["storage_error"] = storage_result.get("error")
    except Exception as exc:
        result["storage_error"] = str(exc)
    self.logger.event("tiktok_language_storage_forced", target_url=target_url, result=result)
    return result


def _inspect_tiktok_language_storage(page: Any) -> dict[str, Any]:
    state: dict[str, Any] = {}
    try:
        state["current_url"] = str(getattr(page, "url", "") or "")
    except Exception:
        state["current_url"] = ""
    try:
        storage = page.evaluate(
            """() => ({
                i18nextLng: localStorage.getItem('i18nextLng') || '',
                selected_lang: localStorage.getItem('selected_lang') || '',
                html_lang: document.documentElement.getAttribute('lang') || ''
            })"""
        )
        if isinstance(storage, dict):
            state["storage"] = storage
    except Exception as exc:
        state["storage_error"] = str(exc)
    context = getattr(page, "context", None)
    cookies = getattr(context, "cookies", None)
    if callable(cookies):
        try:
            raw_cookies = cookies(["https://ads.tiktok.com"])
        except TypeError:
            try:
                raw_cookies = cookies()
            except Exception as exc:
                state["cookies_error"] = str(exc)
                raw_cookies = []
        except Exception as exc:
            state["cookies_error"] = str(exc)
            raw_cookies = []
        if isinstance(raw_cookies, list):
            state["cookies"] = [
                {
                    "name": str(cookie.get("name") or ""),
                    "value": str(cookie.get("value") or ""),
                    "domain": str(cookie.get("domain") or ""),
                }
                for cookie in raw_cookies
                if isinstance(cookie, dict) and str(cookie.get("name") or "") in {"lang_type", "i18next"}
            ]
    return state


def _prepare_simplified_chinese_language_state(self: Any, page: Any, target_url: str) -> Any:
    if not bool(self.workflow_config.get("force_simplified_chinese", True)):
        return page
    _force_tiktok_language_storage(self, page, target_url)
    return page


def _ensure_simplified_chinese(self: Any, page: Any, target_url: str) -> Any:
    if not bool(self.workflow_config.get("force_simplified_chinese", True)):
        self.logger.event("tiktok_language_check_skipped", reason="force_simplified_chinese_disabled")
        return page

    detection = _detect_tiktok_language(page)
    if _language_switch_detected_login_page(page, detection):
        self.logger.event(
            "tiktok_language_switch_login_required",
            current_url=str(getattr(page, "url", "") or ""),
            detection=detection,
        )
        _raise_language_switch_login_required(page, detection)
    if bool(detection.get("is_chinese")):
        self.logger.event(
            "tiktok_language_ready",
            language=detection.get("language", ""),
            matched_markers=detection.get("matched_markers", []),
        )
        return page

    timeout_seconds = max(
        1.0,
        min(180.0, float(self.workflow_config.get("language_switch_timeout_seconds", 60))),
    )
    poll_ms = max(
        200,
        min(3000, int(self.workflow_config.get("language_switch_poll_ms", 500))),
    )
    self.logger.event(
        "tiktok_language_switch_started",
        target_language="zh-CN",
        timeout_seconds=timeout_seconds,
        detection=detection,
    )
    storage_result = _force_tiktok_language_storage(self, page, target_url)
    if (
        storage_result.get("cookies")
        or storage_result.get("storage")
        or storage_result.get("init_script")
        or storage_result.get("context_init_script")
    ):
        _reopen_target_after_language_switch(page, target_url)
        _wait_for_language_switch_page_stable(self, page)
        detection = _detect_tiktok_language(page)
        self.logger.event(
            "tiktok_language_storage_state_after_reopen",
            state=_inspect_tiktok_language_storage(page),
            detection=detection,
        )
        if _language_switch_detected_login_page(page, detection):
            self.logger.event(
                "tiktok_language_switch_login_required",
                current_url=str(getattr(page, "url", "") or ""),
                detection=detection,
            )
            _raise_language_switch_login_required(page, detection)
        if bool(detection.get("is_chinese")):
            self.logger.event(
                "tiktok_language_storage_applied",
                language=detection.get("language", ""),
                matched_markers=detection.get("matched_markers", []),
            )
            return page
    started_at = time.monotonic()
    last_result: Any = None
    attempt = 0
    action_counts: dict[str, int] = {}
    launcher_coordinate_clicked = False
    while time.monotonic() - started_at <= timeout_seconds:
        attempt += 1
        if not launcher_coordinate_clicked:
            launcher_coordinate_clicked = _click_language_launcher_coordinate(
                self,
                page,
                attempt=attempt,
                reason="initial_marked_launcher",
            )
            if launcher_coordinate_clicked:
                try:
                    page.wait_for_timeout(500)
                except Exception:
                    pass
        try:
            last_result = page.evaluate(
                _SWITCH_TIKTOK_LANGUAGE_TO_ZH_CN_SCRIPT,
                {
                    "languageMenuTexts": ["语言", "Language"],
                    "simplifiedChineseTexts": ["简体中文", "中文（简体）", "Chinese (Simplified)", "Simplified Chinese"],
                },
            )
        except Exception as exc:
            last_result = {"clicked": False, "action": "language_switch_script_failed", "error": str(exc)}
        self.logger.event(
            "tiktok_language_switch_probe",
            attempt=attempt,
            result=last_result,
        )
        action = str(last_result.get("action") or "") if isinstance(last_result, dict) else ""
        if action:
            action_counts[action] = action_counts.get(action, 0) + 1
            if action == "open_business_launcher" and action_counts[action] == 2:
                if _click_language_launcher_coordinate(self, page, attempt=attempt, reason=action):
                    last_result = {**last_result, "coordinate_fallback_clicked": True}
            if (
                isinstance(last_result, dict)
                and not bool(last_result.get("clicked"))
                and action in {"business_menu_not_opened", "language_launcher_not_found"}
                and action_counts[action] <= 2
            ):
                if _click_language_launcher_coordinate(self, page, attempt=attempt, reason=action):
                    last_result = {**last_result, "coordinate_fallback_clicked": True}
            if action == "open_business_launcher" and action_counts[action] >= 3:
                last_result = {
                    "clicked": False,
                    "action": "business_menu_not_opened",
                    "reason": "business_menu_not_opened",
                    "after_action": action,
                    "attempts": action_counts[action],
                }
                self.logger.event(
                    "tiktok_language_switch_step_failed",
                    attempt=attempt,
                    result=last_result,
                )
                break
            if (
                not bool(last_result.get("clicked"))
                and action in {
                    "business_menu_not_opened",
                    "user_more_button_not_found",
                    "language_menu_item_not_found",
                    "language_dialog_not_found",
                    "simplified_chinese_option_not_found",
                    "language_launcher_not_found",
                }
                and action_counts[action] >= 3
            ):
                self.logger.event(
                    "tiktok_language_switch_step_failed",
                    attempt=attempt,
                    result=last_result,
                )
                break
        wait_ms = 1500 if isinstance(last_result, dict) and last_result.get("clicked") else poll_ms
        try:
            page.wait_for_timeout(wait_ms)
        except Exception:
            pass
        detection = _detect_tiktok_language(page)
        if _language_switch_detected_login_page(page, detection):
            self.logger.event(
                "tiktok_language_switch_login_required",
                attempt=attempt,
                current_url=str(getattr(page, "url", "") or ""),
                detection=detection,
                last_result=last_result,
            )
            _raise_language_switch_login_required(page, detection)
        if bool(detection.get("is_chinese")):
            _reopen_target_after_language_switch(page, target_url)
            _wait_for_language_switch_page_stable(self, page)
            self.logger.event(
                "tiktok_language_switched",
                language=detection.get("language", ""),
                matched_markers=detection.get("matched_markers", []),
                attempts=attempt,
            )
            return page

    screenshot_path = _save_language_switch_failure_screenshot(self, page)
    self.logger.event(
        "tiktok_language_switch_failed",
        target_language="zh-CN",
        detection=detection,
        last_result=last_result,
        screenshot_path=screenshot_path,
    )
    raise _compiled.WorkflowPauseError(
        f"页面语言不是中文，自动切换简体中文失败: last_result={last_result!r}"
    )


def _handle_ads_with_slot_checkpoint_migration(
    self: Any,
    page: Any,
    target_url: str,
    state: Any,
    campaign: Any,
    adgroup: Any,
    *,
    dry_run: bool,
) -> Any:
    had_previous = hasattr(self, "_active_ad_checkpoint_migration")
    previous = getattr(self, "_active_ad_checkpoint_migration", None)
    self._active_ad_checkpoint_migration = (state, campaign, adgroup)
    try:
        return _ORIGINAL_HANDLE_ADS(
            self,
            page,
            target_url,
            state,
            campaign,
            adgroup,
            dry_run=dry_run,
        )
    finally:
        if had_previous:
            self._active_ad_checkpoint_migration = previous
        else:
            try:
                del self._active_ad_checkpoint_migration
            except AttributeError:
                pass


def _select_single_adgroup_row(
    self: Any,
    page: Any,
    adgroup_name: str,
    row_identity: str,
) -> None:
    payload = {"rowText": adgroup_name, "rowIdentity": row_identity}
    wait_seconds = max(
        1.0,
        float(self.workflow_config.get("adgroup_checkbox_ready_wait_seconds", 10)),
    )
    poll_ms = max(
        100,
        min(2000, int(self.workflow_config.get("adgroup_checkbox_ready_poll_ms", 250))),
    )
    max_attempts = max(1, (int(wait_seconds * 1000) + poll_ms - 1) // poll_ms)

    def read_state() -> dict[str, Any]:
        last_result: Any = None
        for attempt in range(1, max_attempts + 1):
            last_result = page.evaluate(_compiled._ADGROUP_SELECTION_STATE_SCRIPT, payload)
            if isinstance(last_result, dict) and last_result.get("found"):
                return last_result
            reason = last_result.get("reason") if isinstance(last_result, dict) else None
            if reason != "row_checkbox_not_found" or attempt >= max_attempts:
                break
            self.logger.event(
                "adgroup_row_checkbox_waiting",
                adgroup_name=adgroup_name,
                row_identity=row_identity,
                attempt=attempt,
                result=last_result,
            )
            try:
                page.wait_for_timeout(poll_ms)
            except Exception:
                pass
        self.logger.event(
            "adgroup_row_checkbox_not_found",
            adgroup_name=adgroup_name,
            row_identity=row_identity,
            result=last_result,
        )
        raise _compiled.WorkflowPauseError(
            f"\u627e\u4e0d\u5230\u552f\u4e00\u7684\u5e7f\u544a\u7ec4\u590d\u9009\u6846: {adgroup_name}"
        )

    state = read_state()
    for _ in range(20):
        unrelated = [
            row
            for row in state.get("selected_rows") or []
            if isinstance(row, dict) and row.get("row_identity") != row_identity
        ]
        if not unrelated:
            break
        row = unrelated[0]
        page.mouse.click(float(row["x"]), float(row["y"]))
        try:
            page.wait_for_timeout(150)
        except Exception:
            pass
        state = read_state()
    else:
        raise _compiled.WorkflowPauseError(
            f"\u6e05\u9664\u5176\u4ed6\u5e7f\u544a\u7ec4\u9009\u4e2d\u72b6\u6001\u5931\u8d25: {adgroup_name}"
        )

    target = state.get("target") or {}
    if not target.get("checked"):
        page.mouse.click(float(target["x"]), float(target["y"]))

    last_state = state
    for _ in range(15):
        try:
            page.wait_for_timeout(200)
        except Exception:
            pass
        last_state = read_state()
        target = last_state.get("target") or {}
        if (
            target.get("checked") is True
            and int(last_state.get("selected_count") or 0) == 1
            and int(last_state.get("badge_count") or 0) == 1
        ):
            self.logger.event(
                "adgroup_single_row_selected",
                adgroup_name=adgroup_name,
                row_identity=row_identity,
                selected_count=1,
                badge_count=1,
            )
            return
    raise _compiled.WorkflowPauseError(
        f"\u5e7f\u544a\u7ec4\u5355\u9009\u9a8c\u8bc1\u5931\u8d25: {adgroup_name}; state={last_state}"
    )


def _wait_for_adgroup_top_toolbar_copy(
    self: Any,
    page: Any,
    adgroup_name: str,
    row_identity: str,
) -> dict[str, Any]:
    wait_seconds = max(
        1.0,
        float(self.workflow_config.get("adgroup_copy_toolbar_wait_seconds", 6)),
    )
    poll_ms = max(
        100,
        min(2000, int(self.workflow_config.get("adgroup_copy_toolbar_poll_ms", 250))),
    )
    max_attempts = max(1, (int(wait_seconds * 1000) + poll_ms - 1) // poll_ms)
    last_result: Any = None
    for attempt in range(1, max_attempts + 1):
        last_result = page.evaluate(
            _compiled._TOP_TOOLBAR_COPY_TARGET_SCRIPT,
            {"actionText": "\u590d\u5236"},
        )
        if isinstance(last_result, dict) and last_result.get("found"):
            self.logger.event(
                "adgroup_top_toolbar_copy_ready",
                adgroup_name=adgroup_name,
                row_identity=row_identity,
                attempt=attempt,
                result=last_result,
            )
            return last_result
        if attempt == 1 or attempt == max_attempts or attempt % 4 == 0:
            self.logger.event(
                "adgroup_top_toolbar_copy_waiting",
                adgroup_name=adgroup_name,
                row_identity=row_identity,
                attempt=attempt,
                result=last_result,
            )
        try:
            page.wait_for_timeout(poll_ms)
        except Exception:
            pass
    self.logger.event(
        "adgroup_top_toolbar_copy_not_found",
        adgroup_name=adgroup_name,
        row_identity=row_identity,
        result=last_result,
    )
    raise _compiled.WorkflowPauseError(
        f"\u627e\u4e0d\u5230\u9876\u90e8\u5de5\u5177\u680f\u590d\u5236\u6309\u94ae: {adgroup_name}"
    )


def _wait_for_copy_adgroup_dialog(page: Any, *, wait_ms: int = 3000, poll_ms: int = 200) -> bool:
    attempts = max(1, (max(1, wait_ms) + max(1, poll_ms) - 1) // max(1, poll_ms))
    for _ in range(attempts):
        try:
            if page.evaluate(_COPY_ADGROUP_DIALOG_PRESENT_SCRIPT):
                return True
            page.wait_for_timeout(max(1, poll_ms))
        except Exception:
            return False
    return False


def _click_adgroup_top_toolbar_copy_with_locator(page: Any) -> dict[str, Any]:
    locator_factory = getattr(page, "locator", None)
    if not callable(locator_factory):
        return {"clicked": False, "reason": "locator_unavailable"}
    selectors = [
        '[data-testid="campaign-list-toolbar-action-duplicate"]',
        '[data-testid*="toolbar"][data-testid*="duplicate"]',
        '[data-testid*="duplicate"]',
    ]
    last_error = ""
    for selector in selectors:
        try:
            locator = locator_factory(selector).filter(has_text="\u590d\u5236")
            count = locator.count()
            if count <= 0:
                continue
            target = locator.nth(count - 1)
            target.click(timeout=3000, force=True)
            return {"clicked": True, "selector": selector, "count": count}
        except Exception as exc:
            last_error = str(exc)
            continue
    return {"clicked": False, "reason": "locator_copy_not_found", "last_error": last_error}


def _click_adgroup_copy_action_with_stable_identity(self: Any, page: Any, adgroup_name: str) -> None:
    row_identity = str(getattr(self, "_active_adgroup_row_identity", "") or "").strip()
    if row_identity.startswith("dom:slot-row:"):
        self._select_single_adgroup_row(page, adgroup_name, row_identity)
        _update_active_copy_task(self, "selected", selected_count=1)
        toolbar = _wait_for_adgroup_top_toolbar_copy(self, page, adgroup_name, row_identity)
        page.mouse.click(float(toolbar["x"]), float(toolbar["y"]))
        self.logger.event(
            "adgroup_copy_action_clicked",
            adgroup_name=adgroup_name,
            row_identity=row_identity,
            target=toolbar.get("target"),
            text=toolbar.get("text"),
            test_id=toolbar.get("test_id"),
            x=toolbar.get("x"),
            y=toolbar.get("y"),
            width=toolbar.get("width"),
            height=toolbar.get("height"),
        )
        if _wait_for_copy_adgroup_dialog(page):
            return
        locator_retry = _click_adgroup_top_toolbar_copy_with_locator(page)
        self.logger.event(
            "adgroup_top_toolbar_copy_locator_retry",
            adgroup_name=adgroup_name,
            row_identity=row_identity,
            result=locator_retry,
        )
        if locator_retry.get("clicked"):
            try:
                page.wait_for_timeout(500)
            except Exception:
                pass
            return
        self.logger.event(
            "adgroup_top_toolbar_copy_no_dialog",
            adgroup_name=adgroup_name,
            row_identity=row_identity,
            target=toolbar.get("target"),
            test_id=toolbar.get("test_id"),
        )
        more = page.evaluate(_TOP_MORE_BUTTON_SCRIPT, {"buttonText": "\u66f4\u591a"})
        self.logger.event(
            "adgroup_top_more_probe",
            adgroup_name=adgroup_name,
            row_identity=row_identity,
            result=more,
        )
        if isinstance(more, dict) and more.get("found"):
            page.mouse.click(float(more["x"]), float(more["y"]))
            try:
                page.wait_for_timeout(300)
            except Exception:
                pass
            option = page.evaluate(_VISIBLE_COPY_MENU_OPTION_SCRIPT, {"optionText": "\u590d\u5236"})
            self.logger.event(
                "adgroup_top_more_copy_probe",
                adgroup_name=adgroup_name,
                row_identity=row_identity,
                result=option,
            )
            if isinstance(option, dict) and option.get("found"):
                page.mouse.click(float(option["x"]), float(option["y"]))
                self.logger.event(
                    "adgroup_copy_action_clicked",
                    adgroup_name=adgroup_name,
                    row_identity=row_identity,
                    target=option.get("target"),
                    source="top_more",
                )
                if _wait_for_copy_adgroup_dialog(page):
                    return
                self.logger.event(
                    "adgroup_top_more_copy_no_dialog",
                    adgroup_name=adgroup_name,
                    row_identity=row_identity,
                    result=option,
                )

    payload = {
        "rowText": adgroup_name,
        "actionText": "\u590d\u5236",
        "rowIdentity": row_identity,
    }
    result = page.evaluate(_compiled._CLICK_ROW_ACTION_TEXT_SCRIPT, payload)
    if not isinstance(result, dict) or not result.get("found"):
        if row_identity.startswith("dom:slot-row:"):
            hover = page.evaluate(
                _compiled._VIRTUAL_ROW_HOVER_TARGET_SCRIPT,
                {"rowText": adgroup_name, "rowIdentity": row_identity},
            )
            self.logger.event(
                "adgroup_copy_hover_target_detected",
                adgroup_name=adgroup_name,
                row_identity=row_identity,
                result=hover,
            )
            if isinstance(hover, dict) and hover.get("found"):
                page.mouse.move(float(hover["x"]), float(hover["y"]))
                try:
                    page.wait_for_timeout(350)
                except Exception:
                    pass
                result = page.evaluate(_compiled._CLICK_ROW_ACTION_TEXT_SCRIPT, payload)
            if not isinstance(result, dict) or not result.get("found"):
                reveal = page.evaluate(
                    _compiled._REVEAL_ROW_ACTIONS_COLUMN_SCRIPT,
                    {"rowText": adgroup_name, "rowIdentity": row_identity},
                )
                self.logger.event(
                    "adgroup_copy_action_column_revealed",
                    adgroup_name=adgroup_name,
                    row_identity=row_identity,
                    result=reveal,
                )
                try:
                    page.wait_for_timeout(350)
                except Exception:
                    pass
                result = page.evaluate(_compiled._CLICK_ROW_ACTION_TEXT_SCRIPT, payload)
        else:
            reveal = page.evaluate(
                _compiled._REVEAL_ROW_ACTIONS_COLUMN_SCRIPT,
                {"rowText": adgroup_name, "rowIdentity": row_identity},
            )
            self.logger.event(
                "adgroup_copy_action_column_revealed",
                adgroup_name=adgroup_name,
                row_identity=row_identity,
                result=reveal,
            )
            try:
                page.wait_for_timeout(300)
            except Exception:
                pass
            result = page.evaluate(_compiled._CLICK_ROW_ACTION_TEXT_SCRIPT, payload)
    if not isinstance(result, dict) or not result.get("found"):
        self.logger.event(
            "adgroup_copy_action_not_found",
            adgroup_name=adgroup_name,
            row_identity=row_identity,
            result=result,
        )
        raise _compiled.WorkflowPauseError(
            f"\u627e\u4e0d\u5230\u5e7f\u544a\u7ec4\u884c\u590d\u5236\u6309\u94ae: {adgroup_name}"
        )
    page.mouse.click(float(result["x"]), float(result["y"]))
    self.logger.event(
        "adgroup_copy_action_clicked",
        adgroup_name=adgroup_name,
        row_identity=row_identity,
        target=result.get("target"),
        slot=result.get("slot"),
    )


def _update_active_copy_task(self: Any, status: str, **fields: Any) -> None:
    store = getattr(self, "copy_state_store", None)
    task_key = str(getattr(self, "_active_copy_task_key", "") or "").strip()
    if store is None or not task_key or not store.get_task(task_key):
        return
    store.update_task(task_key, status, **fields)


def _is_navigation_context_loss(exc: Exception) -> bool:
    message = str(exc).lower()
    return "execution context was destroyed" in message or "most likely because of a navigation" in message


def _wait_for_navigation_recovery(page: Any, *, timeout_ms: int = 3000, wait_ms: int = 800) -> None:
    try:
        wait_for_load_state = getattr(page, "wait_for_load_state", None)
        if callable(wait_for_load_state):
            wait_for_load_state("domcontentloaded", timeout=timeout_ms)
    except Exception:
        pass
    try:
        page.wait_for_timeout(wait_ms)
    except Exception:
        pass


_ORIGINAL_ENSURE_COLUMN_PRESET = _compiled.TikTokAdsWorkflow._ensure_column_preset


def _ensure_column_preset_with_navigation_retry(
    self: Any,
    page: Any,
    preset_name: str = "中视频预设选项",
    round_id: int | None = None,
) -> Any:
    attempts = max(
        1,
        min(5, int(self.workflow_config.get("column_preset_navigation_retry_attempts", 3))),
    )
    wait_ms = max(
        100,
        min(5000, int(self.workflow_config.get("column_preset_navigation_retry_wait_ms", 800))),
    )
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return _ORIGINAL_ENSURE_COLUMN_PRESET(self, page, preset_name, round_id)
        except Exception as exc:
            if not _is_navigation_context_loss(exc):
                raise
            last_error = exc
            self.logger.event(
                "column_preset_navigation_retry",
                round_id=round_id,
                preset_name=preset_name,
                attempt=attempt,
                max_attempts=attempts,
                error=str(exc),
            )
            if attempt >= attempts:
                break
            _wait_for_navigation_recovery(page, timeout_ms=3000, wait_ms=wait_ms)
    if last_error is not None:
        raise last_error
    return _ORIGINAL_ENSURE_COLUMN_PRESET(self, page, preset_name, round_id)


def _confirm_adgroup_copy_modal_with_checkpoint(self: Any, page: Any) -> Any:
    _update_active_copy_task(self, "copy_modal_opened")
    wait_seconds = max(
        1.0,
        float(self.workflow_config.get("copy_modal_ready_wait_seconds", 30)),
    )
    poll_ms = max(
        100,
        min(2000, int(self.workflow_config.get("copy_modal_ready_poll_ms", 300))),
    )
    max_attempts = max(1, (int(wait_seconds * 1000) + poll_ms - 1) // poll_ms)
    copied_name = None
    last_error: Exception | None = None
    last_probe_result: Any = None
    can_probe_modal = callable(getattr(page, "evaluate", None))
    for attempt in range(1, max_attempts + 1):
        try:
            if can_probe_modal:
                last_probe_result = page.evaluate(
                    _CONFIRM_ADGROUP_COPY_MODAL_SCRIPT,
                    {"buttonText": "复制"},
                )
                self.logger.event(
                    "adgroup_copy_modal_probe",
                    attempt=attempt,
                    waited_ms=(attempt - 1) * poll_ms,
                    result=last_probe_result,
                )
                if not isinstance(last_probe_result, dict) or not last_probe_result.get("found"):
                    reason = (
                        last_probe_result.get("reason", "invalid_probe_result")
                        if isinstance(last_probe_result, dict)
                        else "invalid_probe_result"
                    )
                    raise _compiled.WorkflowPauseError(str(reason))
                page.mouse.click(
                    float(last_probe_result["x"]),
                    float(last_probe_result["y"]),
                )
                copied_name = str(last_probe_result.get("new_adgroup_name") or "").strip()
            else:
                copied_name = _ORIGINAL_CONFIRM_ADGROUP_COPY_MODAL(self, page)
            self.logger.event(
                "adgroup_copy_modal_ready",
                attempt=attempt,
                waited_ms=(attempt - 1) * poll_ms,
                result=last_probe_result,
            )
            break
        except _compiled.WorkflowPauseError as exc:
            last_error = exc
            if attempt >= max_attempts:
                raise _compiled.WorkflowPauseError(
                    f"找不到复制广告组弹窗里的复制按钮: last_probe={last_probe_result!r}"
                ) from exc
            try:
                page.wait_for_timeout(poll_ms)
            except Exception:
                pass
        except Exception as exc:
            if not _is_navigation_context_loss(exc):
                raise
            last_error = exc
            if attempt >= max_attempts:
                raise
            try:
                page.wait_for_timeout(poll_ms)
            except Exception:
                pass
    if copied_name is None and last_error is not None:
        raise last_error
    _update_active_copy_task(
        self,
        "copy_confirmed",
        new_adgroup_name=str(copied_name or ""),
    )
    return copied_name


def _publish_copied_adgroup_with_checkpoint(self: Any, page: Any) -> Any:
    _update_active_copy_task(self, "publish_started")
    return _ORIGINAL_PUBLISH_COPIED_ADGROUP(self, page)


def _set_copied_adgroup_start_now_with_editor_wait(self: Any, page: Any) -> Any:
    wait_seconds = max(
        1.0,
        float(self.workflow_config.get("copy_editor_ready_wait_seconds", 60)),
    )
    poll_ms = max(
        100,
        min(2000, int(self.workflow_config.get("copy_editor_ready_poll_ms", 500))),
    )
    max_attempts = max(1, (int(wait_seconds * 1000) + poll_ms - 1) // poll_ms)
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = _ORIGINAL_SET_COPIED_ADGROUP_START_NOW(self, page)
            self.logger.event(
                "adgroup_copy_editor_ready",
                attempt=attempt,
                waited_ms=(attempt - 1) * poll_ms,
            )
            return result
        except _compiled.WorkflowPauseError as exc:
            last_error = exc
            if attempt >= max_attempts:
                break
            try:
                page.wait_for_timeout(poll_ms)
            except Exception:
                pass
    if last_error is not None:
        raise last_error
    raise _compiled.WorkflowPauseError("copy editor did not become ready")


def _copied_adgroup_editor_ready(self: Any, page: Any, *, context: str) -> bool:
    try:
        result = page.evaluate(_COPIED_ADGROUP_EDITOR_READY_SCRIPT)
    except Exception as exc:
        self.logger.event(
            "adgroup_copy_editor_ready_probe_failed",
            context=context,
            error=str(exc),
        )
        return False
    self.logger.event(
        "adgroup_copy_editor_ready_probe",
        context=context,
        result=result,
    )
    return isinstance(result, dict) and bool(result.get("ready"))


def _click_copied_draft_editor_action(self: Any, page: Any, adgroup_name: str) -> bool:
    result = page.evaluate(
        _COPIED_DRAFT_EDITOR_ACTION_SCRIPT,
        {
            "actionTexts": [
                "\u7f16\u8f91",
                "\u7ee7\u7eed\u7f16\u8f91",
                "\u7ee7\u7eed",
                "Edit",
                "Continue editing",
                "Continue",
            ]
        },
    )
    self.logger.event(
        "adgroup_copy_draft_editor_action_probe",
        adgroup_name=adgroup_name,
        result=result,
    )
    if not isinstance(result, dict) or not result.get("found"):
        return False
    page.mouse.click(float(result["x"]), float(result["y"]))
    try:
        page.wait_for_timeout(2500)
    except Exception:
        pass
    self.logger.event(
        "adgroup_copy_draft_editor_action_clicked",
        adgroup_name=adgroup_name,
        target=result.get("target"),
        text=result.get("text"),
        test_id=result.get("test_id"),
        x=result.get("x"),
        y=result.get("y"),
    )
    return _copied_adgroup_editor_ready(self, page, context="draft_editor_action")


def _open_copied_adgroup_draft_editor(self: Any, page: Any, adgroup_name: str) -> None:
    wait_seconds = max(
        1.0,
        float(self.workflow_config.get("copy_draft_open_wait_seconds", 45)),
    )
    poll_ms = max(
        100,
        min(2000, int(self.workflow_config.get("copy_draft_open_poll_ms", 500))),
    )
    max_attempts = max(1, (int(wait_seconds * 1000) + poll_ms - 1) // poll_ms)
    last_result: Any = None
    for attempt in range(1, max_attempts + 1):
        last_result = page.evaluate(
            _OPEN_ADGROUP_DRAFT_EDITOR_SCRIPT,
            {"adgroupName": adgroup_name},
        )
        self.logger.event(
            "adgroup_copy_draft_open_probe",
            attempt=attempt,
            waited_ms=(attempt - 1) * poll_ms,
            result=last_result,
        )
        if isinstance(last_result, dict) and last_result.get("done"):
            before_url = str(getattr(page, "url", "") or "")
            try:
                self._click_row_name(page, adgroup_name, level="adgroup")
            except Exception as exc:
                self.logger.event(
                    "adgroup_copy_draft_click_row_name_failed",
                    adgroup_name=adgroup_name,
                    error=str(exc),
                    result=last_result,
                )
                page.mouse.click(float(last_result["x"]), float(last_result["y"]))
            try:
                page.wait_for_timeout(2500)
            except Exception:
                pass
            after_url = str(getattr(page, "url", "") or "")
            self.logger.event(
                "adgroup_copy_draft_open_click_finished",
                adgroup_name=adgroup_name,
                before_url=before_url,
                after_url=after_url,
                changed=bool(before_url and after_url and before_url != after_url),
            )
            if _copied_adgroup_editor_ready(self, page, context="draft_name_click"):
                return
            if before_url and after_url == before_url:
                try:
                    page.mouse.dblclick(float(last_result["x"]), float(last_result["y"]))
                    page.wait_for_timeout(2500)
                except Exception:
                    pass
                if _copied_adgroup_editor_ready(self, page, context="draft_name_double_click"):
                    return
            last_result = {
                "done": False,
                "reason": "copied_draft_name_did_not_open_editor",
                "adgroup_name": adgroup_name,
                "before_url": before_url,
                "after_url": after_url,
            }
            if _click_copied_draft_editor_action(self, page, adgroup_name):
                return
        if isinstance(last_result, dict) and last_result.get("action") == "expand_adgroup_drafts":
            try:
                page.mouse.click(float(last_result["x"]), float(last_result["y"]))
                page.wait_for_timeout(800)
            except Exception:
                pass
        if isinstance(last_result, dict) and last_result.get("action") == "select_copied_draft_adgroup":
            try:
                page.mouse.click(float(last_result["x"]), float(last_result["y"]))
                page.wait_for_timeout(800)
            except Exception:
                pass
            if _click_copied_draft_editor_action(self, page, adgroup_name):
                return
        try:
            page.wait_for_timeout(poll_ms)
        except Exception:
            pass
    raise _compiled.WorkflowPauseError(
        f"\u627e\u4e0d\u5230\u5df2\u521b\u5efa\u7684\u5e7f\u544a\u7ec4\u8349\u7a3f: {adgroup_name}; last_probe={last_result!r}"
    )


def _resume_copied_adgroup_publish(
    self: Any,
    page: Any,
    state: Any,
    action_key: str,
    record: dict[str, Any],
    saved: dict[str, Any],
    *,
    action: str,
    reason: str,
    log_filename: str,
    extra_copy_record: dict[str, Any] | None,
) -> None:
    new_adgroup_name = str(saved.get("new_adgroup_name") or record.get("new_adgroup_name") or "").strip()
    if not new_adgroup_name:
        raise _compiled.WorkflowPauseError(
            f"\u5e7f\u544a\u7ec4\u5df2\u590d\u5236\u4f46\u72b6\u6001\u91cc\u6ca1\u6709\u65b0\u5e7f\u544a\u7ec4\u540d: {record.get('adgroup_name')}"
        )
    self.logger.event(
        "adgroup_copy_resume_publish_started",
        campaign_name=record.get("campaign_name"),
        adgroup_name=record.get("adgroup_name"),
        new_adgroup_name=new_adgroup_name,
        saved_status=saved.get("status"),
    )
    before = self._save_screenshot(page, state.round_id, "adgroup_copy_resume_before")
    self._open_copied_adgroup_draft_editor(page, new_adgroup_name)
    self._set_copied_adgroup_start_now(page)
    self._publish_copied_adgroup(page)
    self._wait_for_table(page)
    after = self._save_screenshot(page, state.round_id, "adgroup_copy_after")
    published_at = datetime.now().isoformat(timespec="seconds")
    record.update(
        {
            "copy_published_at": published_at,
            "copy_result": "adgroup_copied_published",
            "new_adgroup_name": new_adgroup_name,
            "copy_before_screenshot": before,
            "copy_after_screenshot": after,
        }
    )
    state.adgroup_records[action_key] = record
    state.mark_adgroup_copied(action_key)
    state.persist()
    copy_record = {
        "processed_at": published_at,
        "round_id": state.round_id,
        "campaign_name": record.get("campaign_name"),
        "campaign_id": record.get("campaign_id"),
        "adgroup_name": record.get("adgroup_name"),
        "adgroup_id": record.get("adgroup_id"),
        "new_adgroup_name": new_adgroup_name,
        "action": action,
        "result": "adgroup_copied_published",
        "reason": reason,
    }
    if extra_copy_record:
        copy_record.update(extra_copy_record)
    self._record_adgroup_copy_action(copy_record, filename=log_filename)
    self.logger.event("adgroup_copy_published", **copy_record)
    _update_active_copy_task(self, "published")


def _copy_and_publish_adgroup_with_stable_identity(
    self: Any,
    page: Any,
    state: Any,
    action_key: str,
    record: dict[str, Any],
    *args: Any,
    **kwargs: Any,
) -> Any:
    had_previous = hasattr(self, "_active_adgroup_row_identity")
    previous = getattr(self, "_active_adgroup_row_identity", "")
    had_previous_task = hasattr(self, "_active_copy_task_key")
    previous_task = getattr(self, "_active_copy_task_key", "")
    row_identity = str(record.get("adgroup_id") or "").strip()
    self._active_adgroup_row_identity = row_identity if _is_stable_dom_identity(row_identity) else ""
    self._active_copy_task_key = str(record.get("task_key") or "").strip()
    try:
        store = getattr(self, "copy_state_store", None)
        task_key = str(getattr(self, "_active_copy_task_key", "") or "").strip()
        saved = store.get_task(task_key) if store is not None and task_key else {}
        if str(saved.get("status") or "") in {"copy_confirmed", "publish_started"}:
            _resume_copied_adgroup_publish(
                self,
                page,
                state,
                action_key,
                record,
                saved,
                action=str(kwargs.get("action") or "\u590d\u5236\u5e7f\u544a\u7ec4\u5e76\u5168\u90e8\u53d1\u5e03"),
                reason=str(kwargs.get("reason") or "\u7eed\u8dd1\u5df2\u590d\u5236\u7684\u5e7f\u544a\u7ec4\u8349\u7a3f\u5e76\u53d1\u5e03"),
                log_filename=str(kwargs.get("log_filename") or "adgroup_copy_actions.csv"),
                extra_copy_record=kwargs.get("extra_copy_record"),
            )
            return None
        result = _ORIGINAL_COPY_AND_PUBLISH_ADGROUP(
            self,
            page,
            state,
            action_key,
            record,
            *args,
            **kwargs,
        )
        _update_active_copy_task(self, "published")
        return result
    except Exception as exc:
        store = getattr(self, "copy_state_store", None)
        task_key = str(getattr(self, "_active_copy_task_key", "") or "").strip()
        saved = store.get_task(task_key) if store is not None and task_key else {}
        saved_status = str(saved.get("status") or "")
        error_text = str(exc)
        retryable_selection_error = any(
            marker in error_text
            for marker in (
                "\u627e\u4e0d\u5230\u552f\u4e00\u7684\u5e7f\u544a\u7ec4\u590d\u9009\u6846",
                "row_checkbox_not_found",
                "row_checkbox_ambiguous",
                "stable_slot_identity_not_found",
                "stable_slot_name_mismatch",
            )
        )
        if retryable_selection_error and saved_status not in {"copy_confirmed", "publish_started"}:
            if store is not None and task_key and saved:
                store.update_task(task_key, "pending", last_error=error_text, retry_deferred=True)
            if hasattr(state, "mark_adgroup_copy_pending"):
                state.mark_adgroup_copy_pending(action_key)
            if hasattr(state, "persist"):
                state.persist()
            self.logger.event(
                "adgroup_copy_retry_deferred",
                task_key=task_key,
                action_key=action_key,
                adgroup_name=record.get("adgroup_name"),
                adgroup_id=record.get("adgroup_id"),
                error=error_text,
                reason="adgroup_row_checkbox_not_ready_or_not_visible",
            )
            return None
        if saved_status in {"copy_confirmed", "publish_started"}:
            store.update_task(task_key, saved_status, last_error=str(exc))
        elif saved:
            store.update_task(task_key, "failed", last_error=str(exc))
        raise
    finally:
        if had_previous:
            self._active_adgroup_row_identity = previous
        else:
            try:
                del self._active_adgroup_row_identity
            except AttributeError:
                pass
        if had_previous_task:
            self._active_copy_task_key = previous_task
        else:
            try:
                del self._active_copy_task_key
            except AttributeError:
                pass


_compiled.TikTokAdsWorkflow._extract_table_rows = _extract_table_rows_with_stable_ad_ids
_compiled.TikTokAdsWorkflow._read_campaigns = _read_campaigns_with_cached_slot_rows
_compiled.TikTokAdsWorkflow._read_ads = _read_ads_with_stable_identity
_compiled.TikTokAdsWorkflow._click_row_switch = _click_row_switch_with_stable_identity
_compiled.TikTokAdsWorkflow._click_optional_confirm = _click_optional_confirm_with_polling
_compiled.TikTokAdsWorkflow._confirm_ad_closed = _confirm_ad_closed_with_stable_identity
_compiled.TikTokAdsWorkflow._close_ad = _close_ad_with_stable_identity
_compiled.TikTokAdsWorkflow.ensure_simplified_chinese = _ensure_simplified_chinese
_compiled.TikTokAdsWorkflow.prepare_simplified_chinese_language_state = _prepare_simplified_chinese_language_state
_compiled.TikTokAdsWorkflow._ensure_column_preset = _ensure_column_preset_with_navigation_retry
_compiled.TikTokAdsWorkflow._handle_ads = _handle_ads_with_slot_checkpoint_migration
_compiled.TikTokAdsWorkflow._select_single_adgroup_row = _select_single_adgroup_row
_compiled.TikTokAdsWorkflow._click_adgroup_copy_action = _click_adgroup_copy_action_with_stable_identity
_compiled.TikTokAdsWorkflow._confirm_adgroup_copy_modal = _confirm_adgroup_copy_modal_with_checkpoint
_compiled.TikTokAdsWorkflow._set_copied_adgroup_start_now = _set_copied_adgroup_start_now_with_editor_wait
_compiled.TikTokAdsWorkflow._open_copied_adgroup_draft_editor = _open_copied_adgroup_draft_editor
_compiled.TikTokAdsWorkflow._publish_copied_adgroup = _publish_copied_adgroup_with_checkpoint
_compiled.TikTokAdsWorkflow._copy_and_publish_adgroup = _copy_and_publish_adgroup_with_stable_identity


def _active_copy_original_task_keys(self: Any) -> set[str]:
    keys = getattr(self, "_active_copy_original_task_keys", None)
    return keys if isinstance(keys, set) else set()


def _copy_original_checkpoint_context(self: Any, target_url: str, *, dry_run: bool) -> CheckpointContext:
    return CheckpointContext(
        target_url=target_url,
        dry_run=bool(dry_run),
        threshold_usd=float(self.workflow_config.get("follower_cost_close_threshold") or 45),
        close_when_switch_unknown=bool(self.workflow_config.get("close_when_switch_unknown", False)),
        campaign_order="bottom_up",
    )


def _polling_state_from_checkpoint(checkpoint_state: Any, checkpoint_store: Any) -> Any:
    return PollingRoundState(
        round_id=int(getattr(checkpoint_state, "round_id", 1) or 1),
        processed_campaigns=set(getattr(checkpoint_state, "processed_campaigns", set()) or set()),
        executed_campaigns=set(getattr(checkpoint_state, "executed_campaigns", set()) or set()),
        processed_adgroups=set(getattr(checkpoint_state, "processed_adgroups", set()) or set()),
        checked_ads=set(getattr(checkpoint_state, "checked_ads", set()) or set()),
        closed_ads=set(getattr(checkpoint_state, "closed_ads", set()) or set()),
        ad_records=dict(getattr(checkpoint_state, "ad_records", {}) or {}),
        closed_adgroups=set(getattr(checkpoint_state, "closed_adgroups", set()) or set()),
        pending_adgroup_copies=set(getattr(checkpoint_state, "pending_adgroup_copies", set()) or set()),
        copied_adgroups=set(getattr(checkpoint_state, "copied_adgroups", set()) or set()),
        adgroup_records=dict(getattr(checkpoint_state, "adgroup_records", {}) or {}),
        adgroup_copy_poll_count=int(getattr(checkpoint_state, "adgroup_copy_poll_count", 0) or 0),
        adgroup_copy_last_campaign_total=int(getattr(checkpoint_state, "adgroup_copy_last_campaign_total", 0) or 0),
        checkpoint_state=checkpoint_state,
        checkpoint_store=checkpoint_store,
        initial_campaigns_executed=len(getattr(checkpoint_state, "executed_campaigns", set()) or set()),
        initial_ads_checked=len(getattr(checkpoint_state, "checked_ads", set()) or set()),
        initial_ads_closed=len(getattr(checkpoint_state, "closed_ads", set()) or set()),
    )


def _abandon_stale_copy_original_tasks(self: Any, state: Any) -> None:
    copy_store = getattr(self, "copy_state_store", None)
    if copy_store is None or not hasattr(copy_store, "abandon_tasks"):
        return
    active_keys = _active_copy_original_task_keys(self)
    stale_keys = [
        key
        for key, task in copy_store.tasks().items()
        if key not in active_keys and task.get("status") not in {"published", "abandoned"}
    ]
    if not stale_keys:
        return
    copy_store.abandon_tasks(
        stale_keys,
        reason="outside current copy-original run scope",
    )
    self.logger.event(
        "copy_original_stale_tasks_abandoned",
        round_id=state.round_id,
        abandoned_tasks=len(stale_keys),
    )


def _copy_original_adgroups_for_campaign(
    self: Any,
    page: Any,
    state: Any,
    campaign: Any,
    *,
    dry_run: bool,
) -> int:
    self._assert_allowed_page(
        page,
        self.task_config.get("target_url") or str(getattr(page, "url", "")),
    )
    self._click_tab(page, "\u5e7f\u544a\u7ec4")
    self._wait_for_table(page)
    copied = 0
    seen: set[str] = set()
    copy_store = getattr(self, "copy_state_store", None)

    while True:
        saw_new = False
        for adgroup in self._read_adgroups(page):
            if not _adgroup_belongs_to_campaign(adgroup, campaign):
                self.logger.event(
                    "copy_original_adgroup_scope_mismatch_skipped",
                    round_id=state.round_id,
                    campaign_name=campaign.name,
                    adgroup_name=adgroup.name,
                )
                continue
            identity = str(adgroup.adgroup_id or adgroup.key or "").strip()
            action_key = f"copy_original|{campaign.key}|{identity}"
            if action_key in seen or action_key in state.copied_adgroups:
                continue
            seen.add(action_key)
            saw_new = True
            if not _is_original_adgroup_name(adgroup.name):
                self.logger.event(
                    "copy_original_adgroup_copy_name_skipped",
                    round_id=state.round_id,
                    campaign_name=campaign.name,
                    adgroup_name=adgroup.name,
                    adgroup_id=identity,
                    reason="name_contains_copy_marker",
                )
                continue
            if not dry_run and not _is_stable_dom_identity(identity):
                raise _compiled.WorkflowPauseError(
                    f"\u539f\u59cb\u5e7f\u544a\u7ec4\u7f3a\u5c11\u7a33\u5b9a\u884c ID: {adgroup.name}"
                )

            task_key = f"{campaign.key}|{identity}"
            active_copy_task_keys = getattr(self, "_active_copy_original_task_keys", None)
            if isinstance(active_copy_task_keys, set):
                active_copy_task_keys.add(task_key)
            record = {
                "task_key": task_key,
                "campaign_name": campaign.name,
                "campaign_id": campaign.campaign_id,
                "adgroup_name": adgroup.name,
                "adgroup_id": identity,
                "scan_order": copied + 1,
            }
            if copy_store is not None:
                copy_store.freeze_tasks([record])
                saved = copy_store.get_task(task_key)
                blocking_tasks = [
                    task
                    for key, task in copy_store.tasks().items()
                    if key != task_key
                    and key in _active_copy_original_task_keys(self)
                    and task.get("status") in {"copy_confirmed", "publish_started"}
                ]
                if blocking_tasks and saved.get("status") not in {"copy_confirmed", "publish_started", "published"}:
                    self.logger.event(
                        "copy_original_adgroup_deferred_until_existing_copy_published",
                        round_id=state.round_id,
                        campaign_name=campaign.name,
                        adgroup_name=adgroup.name,
                        adgroup_id=identity,
                        blocking_tasks=len(blocking_tasks),
                    )
                    continue
                if saved.get("status") == "published":
                    state.mark_adgroup_copied(action_key)
                    continue
                if saved.get("status") in {"copy_confirmed", "publish_started"}:
                    self.logger.event(
                        "copy_original_adgroup_resume_publish_planned",
                        round_id=state.round_id,
                        campaign_name=campaign.name,
                        adgroup_name=adgroup.name,
                        adgroup_id=identity,
                        saved_status=saved.get("status"),
                        new_adgroup_name=saved.get("new_adgroup_name"),
                    )

            if dry_run:
                self.logger.event(
                    "copy_original_adgroup_planned",
                    round_id=state.round_id,
                    campaign_name=campaign.name,
                    adgroup_name=adgroup.name,
                    adgroup_id=identity,
                )
                state.mark_adgroup_copied(action_key)
            else:
                self._copy_and_publish_adgroup(
                    page,
                    state,
                    action_key,
                    record,
                    action="\u590d\u5236\u539f\u59cb\u5e7f\u544a\u7ec4\u5e76\u5168\u90e8\u53d1\u5e03",
                    reason="\u72ec\u7acb\u542f\u52a8\u5668\u590d\u5236\u540d\u79f0\u4e0d\u542b\u526f\u672c\u7684\u5e7f\u544a\u7ec4",
                    log_filename="adgroup_copy_original_actions.csv",
                    extra_copy_record={"scan_order": record["scan_order"]},
                )
            copied += 1

        if saw_new:
            continue
        if self._scroll_table_down(
            page,
            ["\u540d\u79f0", "\u72b6\u6001", "\u5e7f\u544a\u7ec4 ID", "\u6d88\u8017"],
            state.round_id,
            "adgroup",
        ):
            continue
        if self._click_next_page(page, state.round_id, "adgroup"):
            continue
        break
    return copied


def _copy_original_adgroup_identity(adgroup: Any) -> str:
    identity = str(getattr(adgroup, "adgroup_id", None) or getattr(adgroup, "key", None) or "").strip()
    if identity:
        return identity
    return f"row-{int(getattr(adgroup, 'row_index', 0) or 0)}|{getattr(adgroup, 'name', '')}"


def _copy_original_metric_by_adgroup(page: Any, workflow: Any) -> dict[str, float]:
    try:
        rows = workflow._extract_table_rows(
            page,
            ["\u540d\u79f0", "\u72b6\u6001", "\u5f00/\u5173", "\u5e7f\u544a\u7ec4 ID", "\u6d88\u8017", REQUIRED_AD_METRIC_COLUMN],
        )
    except Exception:
        return {}
    metrics: dict[str, float] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        columns = row.get("columns") if isinstance(row.get("columns"), dict) else {}
        raw_metric = ""
        for key, value in columns.items():
            if REQUIRED_AD_METRIC_COLUMN in str(key) or "11000" in str(key):
                raw_metric = str(value or "").strip()
                break
        metric = parse_money_usd(raw_metric)
        name = str(row.get("name_link_text") or columns.get("\u540d\u79f0") or "").strip()
        stable_id = str(row.get("stable_row_id") or columns.get("\u5e7f\u544a\u7ec4 ID") or "").strip()
        if stable_id:
            metrics[stable_id] = metric
        if name:
            metrics[name] = metric
    return metrics


def _copy_original_adgroups_with_metric(self: Any, page: Any) -> list[Any]:
    adgroups = list(self._read_adgroups(page))
    if not adgroups:
        return []
    if any(hasattr(adgroup, "follower_cost_per_11000") for adgroup in adgroups):
        return adgroups
    metrics = _copy_original_metric_by_adgroup(page, self)
    if not metrics:
        return adgroups
    enriched = []
    for adgroup in adgroups:
        identity = _copy_original_adgroup_identity(adgroup)
        metric = metrics.get(identity)
        if metric is None:
            metric = metrics.get(str(getattr(adgroup, "name", "") or "").strip())
        if metric is None:
            enriched.append(adgroup)
            continue
        enriched.append(
            types.SimpleNamespace(
                name=getattr(adgroup, "name", ""),
                status=getattr(adgroup, "status", ""),
                switch_on=getattr(adgroup, "switch_on", None),
                row_index=getattr(adgroup, "row_index", 0),
                adgroup_id=getattr(adgroup, "adgroup_id", None),
                key=getattr(adgroup, "key", identity),
                follower_cost_per_11000=metric,
            )
        )
    return enriched


def _run_copy_original_adgroup_threshold_scan(self: Any, page: Any, state: Any, *, dry_run: bool) -> int:
    threshold = float(self.workflow_config.get("follower_cost_close_threshold") or 45)
    allow_unknown_switch = bool(self.workflow_config.get("close_when_switch_unknown", False))
    campaign = CampaignRow("\u590d\u5236\u539f\u59cb\u5e7f\u544a\u7ec4\u7b5b\u9009\u8303\u56f4", RUNNING_STATUS, True, 0, "copy_original_filter_scope")
    total = self._read_table_total(page, "\u5e7f\u544a\u7ec4")
    seen: set[str] = set()
    closed = 0

    while True:
        saw_new = False
        for adgroup in _copy_original_adgroups_with_metric(self, page):
            identity = _copy_original_adgroup_identity(adgroup)
            action_key = f"{campaign.key}|{identity}"
            if action_key in seen:
                continue
            seen.add(action_key)
            saw_new = True
            follower_cost = float(getattr(adgroup, "follower_cost_per_11000", 0) or 0)
            if not _is_original_adgroup_name(str(getattr(adgroup, "name", ""))):
                self.logger.event(
                    "copy_original_adgroup_copy_name_skipped",
                    round_id=state.round_id,
                    campaign_name=campaign.name,
                    adgroup_name=getattr(adgroup, "name", ""),
                    adgroup_id=identity,
                    reason="name_contains_copy_marker",
                )
                continue
            decision_row = types.SimpleNamespace(
                name=getattr(adgroup, "name", ""),
                status=getattr(adgroup, "status", ""),
                switch_on=getattr(adgroup, "switch_on", None),
                cost_usd=0.0,
                row_index=getattr(adgroup, "row_index", 0),
                follower_cost_per_11000=follower_cost,
            )
            decision = should_close_ad(
                decision_row,
                threshold_usd=threshold,
                allow_unknown_switch=allow_unknown_switch,
            )
            if not decision.allowed:
                self.logger.event(
                    "copy_original_adgroup_threshold_skipped",
                    round_id=state.round_id,
                    adgroup_name=getattr(adgroup, "name", ""),
                    adgroup_id=identity,
                    follower_cost_per_11000=follower_cost,
                    threshold=threshold,
                    reason=decision.reason,
                )
                continue
            if dry_run:
                self.logger.event(
                    "copy_original_adgroup_close_planned",
                    round_id=state.round_id,
                    adgroup_name=getattr(adgroup, "name", ""),
                    adgroup_id=identity,
                    follower_cost_per_11000=follower_cost,
                    threshold=threshold,
                    reason=decision.reason,
                )
                continue
            if not _is_stable_dom_identity(identity):
                raise _compiled.WorkflowPauseError(
                    f"\u539f\u59cb\u5e7f\u544a\u7ec4\u7f3a\u5c11\u7a33\u5b9a\u884c ID: {getattr(adgroup, 'name', '')}"
                )
            self._close_adgroup(
                page,
                state,
                campaign,
                adgroup,
                AdGroupAdScanResult(total=0, checked=0, confirmed_off=0, all_confirmed_off=True),
            )
            record = state.adgroup_records.get(action_key, {})
            if isinstance(record, dict):
                record.update(
                    {
                        "campaign_name": campaign.name,
                        "campaign_id": campaign.campaign_id,
                        "adgroup_name": getattr(adgroup, "name", ""),
                        "adgroup_id": identity,
                        "follower_cost_per_11000": follower_cost,
                        "threshold": threshold,
                        "filter_scope": "copy_original_filter_scope",
                    }
                )
                state.adgroup_records[action_key] = record
            state.mark_adgroup_copy_pending(action_key)
            state.persist()
            closed += 1

        if total and len(seen) >= total:
            break
        if saw_new:
            continue
        if self._scroll_table_down(
            page,
            ["\u540d\u79f0", "\u72b6\u6001", "\u5e7f\u544a\u7ec4 ID", "\u6d88\u8017", REQUIRED_AD_METRIC_COLUMN],
            state.round_id,
            "adgroup",
        ):
            continue
        if self._click_next_page(page, state.round_id, "adgroup"):
            continue
        break
    self.logger.event(
        "copy_original_adgroup_threshold_scan_finished",
        round_id=state.round_id,
        scanned_adgroups=len(seen),
        closed_adgroups=closed,
        total_adgroups=total,
        threshold=threshold,
    )
    return closed


def _run_copy_original_adgroups_with_empty_recovery(self: Any, page: Any, target_url: str, *, dry_run: bool) -> Any:
    checkpoint_store = getattr(self, "checkpoint_store", None)
    if checkpoint_store is not None and hasattr(checkpoint_store, "start_or_resume"):
        checkpoint_context = _copy_original_checkpoint_context(self, target_url, dry_run=dry_run)
        checkpoint_start = checkpoint_store.start_or_resume(checkpoint_context)
        state = _polling_state_from_checkpoint(checkpoint_start.state, checkpoint_store)
        self.round_id = int(getattr(state, "round_id", self.round_id + 1))
    else:
        self.round_id += 1
        state = PollingRoundState(round_id=self.round_id)
    had_active_keys = hasattr(self, "_active_copy_original_task_keys")
    previous_active_keys = getattr(self, "_active_copy_original_task_keys", None)
    self._active_copy_original_task_keys = set()
    self._assert_allowed_page(page, target_url)
    self.logger.event(
        "copy_original_adgroups_started",
        round_id=state.round_id,
        dry_run=dry_run,
    )

    self._wait_for_table(page)
    self._ensure_column_preset(page, "\u4e2d\u89c6\u9891\u9884\u8bbe\u9009\u9879", state.round_id)
    self._click_tab(page, "\u63a8\u5e7f\u7cfb\u5217")
    self._wait_for_table(page)
    filter_keyword = str(self.workflow_config.get("bulk_close_campaign_filter") or "").strip()
    if not filter_keyword:
        self.logger.event(
            "copy_original_campaign_filter_required",
            round_id=state.round_id,
            reason="empty_keyword",
        )
        raise WorkflowPauseError("\u590d\u5236\u539f\u59cb\u5e7f\u544a\u7ec4\u5fc5\u987b\u914d\u7f6e\u4fdd\u5b58\u7684\u7b5b\u9009\u6761\u4ef6\u5173\u952e\u8bcd\uff0c\u5df2\u505c\u6b62\u907f\u514d\u8fdb\u5165\u5168\u91cf\u5e7f\u544a\u7ec4")
    if not self._apply_bulk_campaign_filter(page, filter_keyword, state.round_id):
        raise WorkflowPauseError(f"\u672a\u9009\u4e2d\u4fdd\u5b58\u7684\u7b5b\u9009\u6761\u4ef6: {filter_keyword}")
    self._last_campaign_slot_rows = []
    self._allow_campaign_slot_cache_fallback = True
    campaign_total = self._read_table_total(page, "\u63a8\u5e7f\u7cfb\u5217")
    if campaign_total:
        self.logger.event("copy_top_campaign_list_total_detected", round_id=state.round_id, total=campaign_total)

    self._advance_adgroup_copy_schedule(state, campaign_total=int(campaign_total or 0))
    if state.pending_adgroup_copies:
        copy_interval = int(self._adgroup_copy_interval(campaign_total))
        state.adgroup_copy_poll_count = max(int(state.adgroup_copy_poll_count or 0), copy_interval)
        self.logger.event(
            "copy_original_pending_adgroups_due_now",
            round_id=state.round_id,
            pending_adgroup_copies=len(state.pending_adgroup_copies),
            copy_interval=copy_interval,
        )
    self._process_pending_adgroup_copies(
        page,
        target_url,
        state,
        dry_run=dry_run,
        campaign_total=campaign_total,
    )
    state.persist()
    self._click_tab(page, "\u5e7f\u544a\u7ec4")
    self._wait_for_table(page)
    self._ensure_column_preset(page, "\u4e2d\u89c6\u9891\u9884\u8bbe\u9009\u9879", state.round_id)
    self._assert_required_ad_metric_column_visible(page, state.round_id)
    sort_applied = self._sort_follower_cost_desc(page, dry_run=dry_run, round_id=state.round_id)
    if not sort_applied:
        self.logger.event(
            "copy_original_follower_cost_sort_required",
            round_id=state.round_id,
            message="11000\u7c89\u6210\u672c\u964d\u5e8f\u672a\u786e\u8ba4\uff0c\u5df2\u505c\u6b62\u672c\u8f6e\uff0c\u7981\u6b62\u672a\u964d\u5e8f\u65f6\u6267\u884c\u5e7f\u544a\u7ec4\u5173\u505c",
        )
        raise WorkflowPauseError("\u590d\u5236\u539f\u59cb\u5e7f\u544a\u7ec4\u5fc5\u987b\u5148\u786e\u8ba4 11000\u7c89\u6210\u672c\u964d\u5e8f\uff0c\u5df2\u505c\u6b62\u672c\u8f6e")
    _run_copy_original_adgroup_threshold_scan(self, page, state, dry_run=dry_run)

    _abandon_stale_copy_original_tasks(self, state)
    if checkpoint_store is not None and hasattr(checkpoint_store, "complete"):
        state.persist()
        checkpoint_store.complete(state.checkpoint_state)
    self.logger.event(
        "copy_original_adgroups_finished",
        round_id=state.round_id,
        campaigns_executed=len(state.executed_campaigns),
        copied_adgroups=len(state.copied_adgroups),
        pending_adgroup_copies=len(state.pending_adgroup_copies),
        message=(
            f"原始广告组复制完成：处理推广系列 {len(state.executed_campaigns)} 个，"
            f"复制发布广告组 {len(state.copied_adgroups)} 个"
        ),
    )
    try:
        return state
    finally:
        if had_active_keys:
            self._active_copy_original_task_keys = previous_active_keys
        else:
            try:
                del self._active_copy_original_task_keys
            except AttributeError:
                pass


_BULK_FILTER_CAMPAIGN_SCRIPT = r"""
async ({ keyword }) => {
  keyword = String(keyword || '').trim();
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seen = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seen.has(current)) continue;
      seen.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') ||
    el.getAttribute('title') || el.getAttribute('placeholder') || ''
  );
  const visibleOptionTexts = () => {
    const seen = new Set();
    return deepElements()
      .filter(visible)
      .map(textOf)
      .filter((text) => text && text.length <= 160)
      .filter((text) => {
        if (seen.has(text)) return false;
        seen.add(text);
        return true;
      })
      .slice(0, 80);
  };
  const clickAt = (x, y) => {
    const target = document.elementFromPoint(x, y);
    if (!target) return { clicked: false, reason: 'element_from_point_not_found', x, y };
    for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
      target.dispatchEvent(new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        view: window,
        clientX: x,
        clientY: y,
      }));
    }
    return { clicked: true, target_text: textOf(target), x, y };
  };
  const clickKeywordTextRange = () => {
    if (!keyword) return null;
    const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
    const matches = [];
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const text = normalize(node.nodeValue || '');
      const parent = node.parentElement;
      if (!text || !text.includes(keyword) || !visible(parent)) continue;
      if (text.length > Math.max(keyword.length + 40, keyword.length * 4)) continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      const rects = Array.from(range.getClientRects())
        .filter((rect) => rect.width > 0 && rect.height > 0);
      range.detach();
      for (const rect of rects) {
        if (rect.bottom < 100 || rect.right < 0 || rect.left > window.innerWidth || rect.top > window.innerHeight) continue;
        const score = (text === keyword ? 200 : 120) + (rect.top > 120 && rect.left < 420 ? 20 : 0);
        matches.push({ text, rect, score });
      }
    }
    matches.sort((a, b) => b.score - a.score || a.rect.top - b.rect.top);
    const match = matches[0];
    if (!match) return null;
    const x = Math.min(Math.max(match.rect.left + match.rect.width / 2, 1), window.innerWidth - 1);
    const y = Math.min(Math.max(match.rect.top + match.rect.height / 2, 1), window.innerHeight - 1);
    const clickResult = clickAt(x, y);
    return { ...clickResult, text: match.text, score: match.score };
  };
  const looksLikeBroadDropdownPanel = (el, text) => {
    if (!keyword || !text || text === keyword || !text.includes(keyword)) return false;
    const tooLongForOneOption = text.length > Math.max(keyword.length + 40, keyword.length * 4);
    if (!tooLongForOneOption) return false;
    const childTexts = Array.from(el.querySelectorAll ? el.querySelectorAll('*') : [])
      .filter(visible)
      .map(textOf)
      .filter((childText) => childText && childText !== text && childText.includes(keyword));
    return childTexts.length > 0 || /Filter|Search|new|cancel|save|保存|取消|筛选|选择/i.test(text);
  };
  const scoreFilterInput = (el) => {
    const rect = el.getBoundingClientRect();
    const text = textOf(el);
    let score = 0;
    const debug = [];
    if (/搜索并筛选|支持多个关键词搜索/i.test(text)) {
      score += 200;
      debug.push('table_search_placeholder');
    }
    if (/筛选|Filter/i.test(text)) {
      score += 60;
      debug.push('filter_text');
    }
    if (/搜索|Search/i.test(text)) {
      score += 20;
      debug.push('search_text');
    }
    if (rect.top > 220) {
      score += 80;
      debug.push('below_header_toolbar');
    }
    if (rect.width >= 300) {
      score += 20;
      debug.push('wide_filter_input');
    }
    if (rect.top < 220 && !/搜索并筛选|支持多个关键词搜索/i.test(text)) {
      score -= 160;
      debug.push('global_search_penalty');
    }
    return { el, score, debug, text, top: rect.top, left: rect.left, width: rect.width };
  };
  const inputCandidates = deepElements()
    .filter((el) => el.matches && el.matches('input,textarea'))
    .filter(visible)
    .map(scoreFilterInput)
    .filter((item) => item.score > 0)
    .sort((a, b) => b.score - a.score);
  const picked = inputCandidates[0];
  const input = picked ? picked.el : null;
  if (!input) return { applied: false, reason: 'filter_input_not_found' };
  input.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  input.click();
  await sleep(500);
  const optionCandidates = deepElements()
    .filter((el) => el.matches && el.matches('button,[role="button"],li,div,span'))
    .filter(visible)
    .map((el) => {
      const rect = el.getBoundingClientRect();
      const text = textOf(el);
      const keywordMatched = keyword && (text === keyword || text.includes(keyword));
      let score = 0;
      const debug = [];
      if (text === keyword) {
        score += 200;
        debug.push('saved_filter_option_exact');
      } else if (keyword && text.includes(keyword)) {
        score += 120;
        debug.push('saved_filter_option_contains');
      }
      if (/保存的筛选条件/i.test(text)) {
        score -= 80;
        debug.push('saved_filter_header');
      }
      if (/筛选条件|按选择筛选|状态|推广目标|广告位|商品库|指标|定向|推广系列设置|广告组设置/i.test(text)) {
        score -= 50;
        debug.push('filter_category_penalty');
      }
      const broadDropdownPanel = looksLikeBroadDropdownPanel(el, text);
      if (broadDropdownPanel) {
        score -= 500;
        debug.push('saved_filter_broad_container');
      }
      if (rect.top > 120 && rect.left < 420) {
        score += 20;
        debug.push('filter_dropdown_region');
      }
      return { el, rect, text, score, debug, keywordMatched, broadDropdownPanel };
    })
    .filter((item) => item.keywordMatched && !item.broadDropdownPanel)
    .filter((item) => item.score > 0)
    .sort((a, b) => b.score - a.score);
  const option = optionCandidates[0];
  if (!option) {
    const textRangeClick = clickKeywordTextRange();
    if (textRangeClick && textRangeClick.clicked) {
      return {
        applied: true,
        clicked: true,
        keyword,
        selected_text: textRangeClick.text,
        selected_source: 'saved_filter_text_range',
        option_score: textRangeClick.score,
        option_debug: ['keyword_text_range'],
        text_click: textRangeClick,
        input_text: picked ? picked.text : '',
        input_score: picked ? picked.score : 0,
        input_debug: picked ? picked.debug : [],
        input_top: picked ? picked.top : 0,
        visible_option_texts: visibleOptionTexts(),
      };
    }
    return {
      applied: false,
      reason: 'saved_filter_option_not_found',
      keyword,
      input_text: picked ? picked.text : '',
      input_score: picked ? picked.score : 0,
      input_debug: picked ? picked.debug : [],
      visible_option_texts: visibleOptionTexts(),
    };
  }
  const optionX = Math.min(Math.max(option.rect.left + option.rect.width / 2, 1), window.innerWidth - 1);
  const optionY = Math.min(Math.max(option.rect.top + option.rect.height / 2, 1), window.innerHeight - 1);
  const clickResult = clickAt(optionX, optionY);
  return {
    applied: true,
    clicked: Boolean(clickResult.clicked),
    keyword,
    selected_text: option.text,
    selected_source: 'saved_filter_option',
    option_score: option.score,
    option_debug: option.debug,
    option_click: clickResult,
    input_text: picked ? picked.text : '',
    input_score: picked ? picked.score : 0,
    input_debug: picked ? picked.debug : [],
    input_top: picked ? picked.top : 0,
  };
}
"""

_BULK_FILTER_CAMPAIGN_VERIFY_SCRIPT = r"""
({ keyword }) => {
  keyword = String(keyword || '').replace(/\s+/g, ' ').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seen = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seen.has(current)) continue;
      seen.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') ||
    el.getAttribute('title') || el.getAttribute('placeholder') || el.getAttribute('value') || ''
  );
  const attrsOf = (el) => normalize(
    String(el.getAttribute('role') || '') + ' ' +
    String(el.className || '') + ' ' +
    String(el.getAttribute('data-testid') || '') + ' ' +
    String(el.getAttribute('aria-label') || '')
  );
  const insideMenuLike = (el) => {
    let node = el;
    while (node && node !== document.body && node !== document.documentElement) {
      const attrs = attrsOf(node);
      if (/\b(option|menu|menuitem|listbox)\b/i.test(String(node.getAttribute('role') || ''))) return true;
      if (/dropdown|popover|popup|menu|listbox|select-option|option-item/i.test(attrs)) return true;
      node = node.parentElement;
    }
    return false;
  };
  const all = deepElements().filter(visible);
  const savedFilterMenuOpen = all.some((el) => {
    const text = textOf(el);
    return text.includes('保存的筛选条件') && text.includes(keyword);
  });
  const filterInputs = all
    .filter((el) => el.matches && el.matches('input,textarea'))
    .filter((el) => {
      const rect = el.getBoundingClientRect();
      const text = textOf(el);
      return rect.top > 120 && rect.top < 360 && rect.left < 720 && /搜索并筛选|支持多个关键词搜索|筛选|Filter|Search/i.test(text);
    });
  const inputValues = filterInputs.map((el) => normalize(el.value || el.getAttribute('value') || textOf(el))).filter(Boolean);
  const selectedInput = inputValues.find((text) => text.includes(keyword));
  const filterTop = filterInputs.length
    ? Math.min(...filterInputs.map((el) => el.getBoundingClientRect().top))
    : 0;
  const selectedChips = all
    .filter((el) => {
      const rect = el.getBoundingClientRect();
      if (rect.top < 120 || rect.top > 430 || rect.left > 900) return false;
      const text = textOf(el);
      if (!text.includes(keyword)) return false;
      if (text.includes('保存的筛选条件')) return false;
      if (insideMenuLike(el)) return false;
      if (filterTop && rect.top > filterTop + 45 && rect.left < 520) return false;
      if (text.length > Math.max(keyword.length + 80, keyword.length * 5)) return false;
      return /筛选|filter|tag|chip|selected|选择|已选|ks-|Byte/i.test(String(el.className || '') + ' ' + String(el.getAttribute('data-testid') || '') + ' ' + text);
    })
    .map((el) => textOf(el));
  const selected = Boolean(selectedInput || selectedChips.length);
  return {
    selected,
    keyword,
    saved_filter_menu_open: savedFilterMenuOpen,
    selected_input: selectedInput || '',
    selected_chips: selectedChips.slice(0, 20),
    input_values: inputValues.slice(0, 20),
  };
}
"""


_SORT_COLUMN_DESC_BY_TITLE_SCRIPT = r"""
async ({ columnTitle, descTexts }) => {
  columnTitle = String(columnTitle || '').trim();
  descTexts = Array.isArray(descTexts) ? descTexts.map((value) => String(value || '').trim()).filter(Boolean) : [];
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seen = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seen.has(current)) continue;
      seen.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || ''
  );
  const optionTexts = [...new Set([...descTexts, '降序', '从高到低', '由高到低', 'Descending', 'desc'])];
  const visibleOptionTexts = () => {
    const seen = new Set();
    return deepElements()
      .filter(visible)
      .map(textOf)
      .filter((text) => text && text.length <= 120)
      .filter((text) => {
        if (seen.has(text)) return false;
        seen.add(text);
        return true;
      })
      .slice(0, 80);
  };
  const looksLikeTableContainer = (el) => {
    const text = textOf(el);
    if (!text.includes(columnTitle)) return false;
    if (text.length > Math.max(columnTitle.length + 80, columnTitle.length * 6)) return true;
    const rect = el.getBoundingClientRect();
    return rect.width > 360 && rect.height > 120;
  };
  const titles = deepElements()
    .filter(visible)
    .filter((el) => {
      const slot = el.getAttribute && String(el.getAttribute('slot') || '');
      return slot.startsWith('title-') || /column|header|th/i.test(String(el.className || el.tagName || ''));
    })
    .filter((el) => textOf(el).includes(columnTitle))
    .filter((el) => !looksLikeTableContainer(el));
  const title = titles[0] || deepElements()
    .filter(visible)
    .find((el) => textOf(el) === columnTitle && !looksLikeTableContainer(el));
  if (!title) return { clicked: false, reason: 'column_title_not_found', columnTitle };
  title.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  const trigger = title.closest('button,[role="button"],th,[class*="Header"],[class*="header"],[slot^="title-"]') || title;
  if (looksLikeTableContainer(trigger)) {
    return { clicked: false, reason: 'table_container_rejected', columnTitle, target_text: textOf(trigger).slice(0, 240) };
  }
  const rectInfo = (el) => {
    const rect = el.getBoundingClientRect();
    return {
      left: Math.round(rect.left),
      top: Math.round(rect.top),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  };
  const titleRect = title.getBoundingClientRect();
  const headerRoot = trigger.closest('th,[role="columnheader"],[class*="Header"],[class*="header"],[slot^="title-"]') || trigger.parentElement || trigger;
  const findDescOptions = () => deepElements()
      .filter((el) => el.matches && el.matches('button,[role="button"],li,div,span'))
      .filter(visible)
      .filter((el) => {
        const text = textOf(el);
        return optionTexts.some((item) => text === item || text.includes(item));
      });
  const clickDescOptionAfter = async (menuTrigger, source) => {
    menuTrigger.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    menuTrigger.click();
    await sleep(600);
    let options = [];
    for (let attempt = 0; attempt < 8; attempt++) {
      options = findDescOptions();
      if (options.length) break;
      await sleep(250);
    }
    const option = options[0];
    if (!option) return null;
    option.click();
    return {
      clicked: true,
      columnTitle,
      text: textOf(option),
      source,
      trigger_text: textOf(menuTrigger).slice(0, 240),
      trigger_rect: rectInfo(menuTrigger),
      visible_option_texts: visibleOptionTexts(),
    };
  };
  const clickDescOptionAtPoint = async (x, y, source) => {
    const target = document.elementFromPoint(x, y);
    if (!target) return null;
    const beforeTexts = visibleOptionTexts();
    const dispatch = (type, extra = {}) => {
      const event = new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        composed: true,
        view: window,
        clientX: x,
        clientY: y,
        button: 0,
        buttons: type === 'mouseup' || type === 'click' ? 0 : 1,
        ...extra,
      });
      target.dispatchEvent(event);
    };
    dispatch('mousemove', { buttons: 0 });
    dispatch('mouseover', { buttons: 0 });
    dispatch('mousedown');
    await sleep(80);
    dispatch('mouseup', { buttons: 0 });
    dispatch('click', { buttons: 0 });
    await sleep(600);
    let options = [];
    for (let attempt = 0; attempt < 8; attempt++) {
      options = findDescOptions();
      if (options.length) break;
      await sleep(250);
    }
    const option = options[0];
    if (!option) {
      return {
        clicked: false,
        columnTitle,
        source,
        reason: 'desc_option_not_opened_at_point',
        point: { x: Math.round(x), y: Math.round(y) },
        point_target_text: textOf(target).slice(0, 160),
        point_target_rect: rectInfo(target),
        before_option_texts: beforeTexts,
        visible_option_texts: visibleOptionTexts(),
      };
    }
    option.click();
    return {
      clicked: true,
      columnTitle,
      text: textOf(option),
      source,
      point: { x: Math.round(x), y: Math.round(y) },
      point_target_text: textOf(target).slice(0, 160),
      point_target_rect: rectInfo(target),
      visible_option_texts: visibleOptionTexts(),
    };
  };
  const pointClicks = [
    [titleRect.left - 8, titleRect.top + titleRect.height / 2],
    [titleRect.left - 16, titleRect.top + titleRect.height / 2],
    [titleRect.left - 24, titleRect.top + titleRect.height / 2],
    [titleRect.left - 36, titleRect.top + titleRect.height / 2],
    [titleRect.left - 48, titleRect.top + titleRect.height / 2],
    [titleRect.left - 64, titleRect.top + titleRect.height / 2],
    [titleRect.left - 80, titleRect.top + titleRect.height / 2],
    [titleRect.left + 8, titleRect.top + titleRect.height / 2],
  ];
  for (const [x, y] of pointClicks) {
    if (x < 0 || y < 0) continue;
    const pointResult = await clickDescOptionAtPoint(x, y, 'column_header_left_dropdown_desc_option');
    if (pointResult && pointResult.clicked) return pointResult;
  }
  const menuTriggerCandidates = Array.from(headerRoot.querySelectorAll ? headerRoot.querySelectorAll('button,[role="button"],span,div') : [])
    .filter((el) => el !== title && el !== trigger && visible(el))
    .filter((el) => !looksLikeTableContainer(el))
    .map((el) => {
      const rect = el.getBoundingClientRect();
      const label = normalize([
        el.getAttribute && el.getAttribute('aria-label'),
        el.getAttribute && el.getAttribute('title'),
        el.getAttribute && el.getAttribute('class'),
        textOf(el),
      ].filter(Boolean).join(' '));
      const centerY = rect.top + rect.height / 2;
      const titleCenterY = titleRect.top + titleRect.height / 2;
      const nearTitle = Math.abs(centerY - titleCenterY) <= 28 && rect.right >= titleRect.left - 56 && rect.left <= titleRect.right + 72;
      const compact = rect.width <= 42 && rect.height <= 42 && rect.width >= 6 && rect.height >= 6;
      const labelLooksLikeMenu = /menu|more|dropdown|drop-down|chevron|arrow|sort|filter|down|鎺掑簭|绛涢€?|闄嶅簭|鍗囧簭/i.test(label);
      return { el, rect, label, nearTitle, compact, labelLooksLikeMenu };
    })
    .filter((item) => item.nearTitle && (item.compact || item.labelLooksLikeMenu))
    .sort((a, b) => {
      const aLeftOfTitle = a.rect.right <= titleRect.left + 8 ? 0 : 1;
      const bLeftOfTitle = b.rect.right <= titleRect.left + 8 ? 0 : 1;
      return aLeftOfTitle - bLeftOfTitle || Math.abs(a.rect.right - titleRect.left) - Math.abs(b.rect.right - titleRect.left);
    });
  for (const candidate of menuTriggerCandidates.slice(0, 3)) {
    const menuResult = await clickDescOptionAfter(candidate.el, 'column_header_menu_desc_option');
    if (menuResult) return menuResult;
  }
  const triggerMenuResult = await clickDescOptionAfter(trigger, 'column_header_desc_option');
  if (triggerMenuResult) return triggerMenuResult;
  const option = findDescOptions()[0];
  if (option) {
    option.click();
    return { clicked: true, columnTitle, text: textOf(option), source: 'existing_desc_option', visible_option_texts: visibleOptionTexts() };
  }
  if (!option) {
    const iconCandidates = Array.from(headerRoot.querySelectorAll ? headerRoot.querySelectorAll('button,[role="button"],svg,i,span,div') : [])
      .filter((el) => el !== trigger && visible(el))
      .filter((el) => !looksLikeTableContainer(el))
      .map((el) => {
        const rect = el.getBoundingClientRect();
        const label = normalize([
          el.getAttribute && el.getAttribute('aria-label'),
          el.getAttribute && el.getAttribute('title'),
          el.getAttribute && el.getAttribute('class'),
          textOf(el),
        ].filter(Boolean).join(' '));
        const nearTitle = rect.left >= titleRect.left - 8 && rect.left <= titleRect.right + 72 && Math.abs((rect.top + rect.height / 2) - (titleRect.top + titleRect.height / 2)) <= 28;
        const looksSortable = /sort|arrow|down|up|desc|asc|排序|降序|升序/i.test(label) || (rect.width <= 34 && rect.height <= 34 && rect.width >= 4 && rect.height >= 4);
        return { el, rect, label, nearTitle, looksSortable };
      })
      .filter((item) => item.nearTitle && item.looksSortable)
      .sort((a, b) => (b.rect.left - a.rect.left) || (a.rect.width * a.rect.height - b.rect.width * b.rect.height));
    if (iconCandidates.length) {
      const candidate = iconCandidates[0];
      candidate.el.click();
      return {
        clicked: true,
        columnTitle,
        source: 'column_header_sort_icon',
        trigger_text: textOf(trigger).slice(0, 240),
        target_text: textOf(candidate.el).slice(0, 120),
        target_label: candidate.label.slice(0, 160),
        target_rect: rectInfo(candidate.el),
        visible_option_texts: visibleOptionTexts(),
      };
    }
    return {
      clicked: true,
      columnTitle,
      source: 'column_header_direct_toggle',
      reason: 'sort_option_not_present',
      trigger_text: textOf(trigger).slice(0, 240),
      trigger_rect: rectInfo(trigger),
      visible_option_texts: visibleOptionTexts(),
    };
  }
  return { clicked: false, columnTitle, reason: 'unreachable_sort_option_state', visible_option_texts: visibleOptionTexts() };
}
"""


_SORT_COLUMN_MENU_POINTS_BY_TITLE_SCRIPT = r"""
({ columnTitle }) => {
  columnTitle = String(columnTitle || '').trim();
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style && style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || ''
  );
  const deepElements = (root = document) => {
    const result = [];
    const queue = [root];
    const seen = new Set();
    while (queue.length) {
      const current = queue.shift();
      if (!current || seen.has(current)) continue;
      seen.add(current);
      const elements = current.querySelectorAll ? Array.from(current.querySelectorAll('*')) : [];
      for (const el of elements) {
        result.push(el);
        if (el.shadowRoot) queue.push(el.shadowRoot);
      }
    }
    return result;
  };
  const rectInfo = (el) => {
    const rect = el.getBoundingClientRect();
    return {
      left: Math.round(rect.left),
      top: Math.round(rect.top),
      right: Math.round(rect.right),
      bottom: Math.round(rect.bottom),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      centerX: Math.round(rect.left + rect.width / 2),
      centerY: Math.round(rect.top + rect.height / 2),
    };
  };
  const looksLikeTableContainer = (el) => {
    const text = textOf(el);
    if (!text.includes(columnTitle)) return false;
    const rect = el.getBoundingClientRect();
    return text.length > Math.max(columnTitle.length + 80, columnTitle.length * 6) || (rect.width > 360 && rect.height > 120);
  };
  const title = deepElements()
    .filter(visible)
    .filter((el) => textOf(el).includes(columnTitle))
    .filter((el) => !looksLikeTableContainer(el))
    .sort((a, b) => {
      const ar = a.getBoundingClientRect();
      const br = b.getBoundingClientRect();
      return (ar.width * ar.height) - (br.width * br.height);
    })[0];
  if (!title) return { found: false, reason: 'column_title_not_found', columnTitle };
  title.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  const titleRect = title.getBoundingClientRect();
  const header = title.closest('th,[role="columnheader"],[class*="Header"],[class*="header"],[slot^="title-"]') || title.parentElement || title;
  const headerRect = header.getBoundingClientRect();
  const y = titleRect.top + titleRect.height / 2;
  const rawPoints = [];
  const addPoint = (x, reason) => {
    if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0) return;
    rawPoints.push({ x: Math.round(x), y: Math.round(y), reason });
  };
  for (const offset of [8, 14, 20, 28, 36, 48, 60, 72, 88, 104, 120]) {
    addPoint(titleRect.left - offset, `title_left_minus_${offset}`);
  }
  for (const offset of [6, 14, 24, 36, 48]) {
    addPoint(headerRect.left + offset, `header_left_plus_${offset}`);
  }
  addPoint(titleRect.left + 8, 'title_inside_left');
  const childCandidates = Array.from(header.querySelectorAll ? header.querySelectorAll('button,[role="button"],span,div,svg,i') : [])
    .filter(visible)
    .map((el) => ({ el, rect: el.getBoundingClientRect(), text: textOf(el) }))
    .filter((item) => {
      const centerY = item.rect.top + item.rect.height / 2;
      return Math.abs(centerY - y) <= 28
        && item.rect.width >= 4
        && item.rect.height >= 4
        && item.rect.width <= 64
        && item.rect.height <= 64
        && item.rect.left >= headerRect.left - 8
        && item.rect.right <= titleRect.right + 72;
    })
    .sort((a, b) => Math.abs(a.rect.right - titleRect.left) - Math.abs(b.rect.right - titleRect.left));
  for (const item of childCandidates.slice(0, 8)) {
    rawPoints.unshift({
      x: Math.round(item.rect.left + item.rect.width / 2),
      y: Math.round(item.rect.top + item.rect.height / 2),
      reason: 'compact_header_child',
      text: item.text.slice(0, 80),
      rect: rectInfo(item.el),
    });
  }
  const seen = new Set();
  const points = rawPoints.filter((point) => {
    const key = `${point.x}:${point.y}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).slice(0, 20);
  return {
    found: true,
    columnTitle,
    title_text: textOf(title).slice(0, 160),
    title_rect: rectInfo(title),
    header_rect: rectInfo(header),
    points,
  };
}
"""


def _write_csv_append(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


_RECHARGE_GUARD_DEFAULT_KEYWORDS = [
    "账户余额已用完",
    "超出推广系列预算",
    "账号余额不足",
    "账户余额不足",
]


_RECHARGE_GUARD_SCRIPT = r"""
(config = {}) => {
  const rechargeGuard = true;
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const keywords = Array.isArray(config.keywords) && config.keywords.length
    ? config.keywords.map(normalize).filter(Boolean)
    : ['账户余额已用完', '超出推广系列预算', '账号余额不足', '账户余额不足'];
  const text = normalize(document.body ? document.body.innerText : '');
  const snippet = (keyword) => {
    const index = text.indexOf(keyword);
    if (index < 0) return text.slice(0, 220);
    return text.slice(Math.max(0, index - 80), Math.min(text.length, index + keyword.length + 140));
  };
  const budgetKeyword = '超出推广系列预算';
  if (text.includes('未投放') && text.includes(budgetKeyword)) {
    return {
      required: true,
      trigger_type: 'campaign_budget',
      keyword: budgetKeyword,
      text: snippet(budgetKeyword),
      rechargeGuard,
    };
  }
  const found = keywords.find((keyword) => text.includes(keyword));
  if (found) {
    return {
      required: true,
      trigger_type: found.includes('预算') ? 'campaign_budget' : 'account_balance',
      keyword: found,
      text: snippet(found),
      rechargeGuard,
    };
  }
  return {
    required: false,
    trigger_type: '',
    keyword: '',
    text: text.slice(0, 220),
    rechargeGuard,
  };
}
"""


def _truthy_config(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on", "是", "启用"}


def _log_dir_for_workflow(self: Any) -> Path:
    config = getattr(self, "config", {}) or {}
    return Path(getattr(self.logger, "log_dir", None) or config.get("log_dir") or "logs")


def _write_recharge_event_file(
    self: Any,
    *,
    round_id: int,
    source: str,
    detection: dict[str, Any],
    recharge_url: str,
    opened: bool,
    note: str,
) -> None:
    path = _log_dir_for_workflow(self) / "recharge_events.csv"
    try:
        _write_csv_append(
            path,
            [
                "时间",
                "轮次",
                "来源流程",
                "触发类型",
                "命中关键词",
                "检测文案",
                "充值页面",
                "是否打开新页面",
                "说明",
            ],
            [
                {
                    "时间": datetime.now().isoformat(timespec="seconds"),
                    "轮次": round_id,
                    "来源流程": source,
                    "触发类型": detection.get("trigger_type", ""),
                    "命中关键词": detection.get("keyword", ""),
                    "检测文案": detection.get("text", ""),
                    "充值页面": recharge_url,
                    "是否打开新页面": "是" if opened else "否",
                    "说明": note,
                }
            ],
        )
    except Exception as exc:
        self.logger.event("recharge_event_write_failed", round_id=round_id, error=str(exc))


def _detect_recharge_required(self: Any, page: Any, round_id: int) -> dict[str, Any]:
    if not _truthy_config(self.workflow_config.get("recharge_guard_enabled"), True):
        return {"required": False, "reason": "disabled"}
    evaluate = getattr(page, "evaluate", None)
    if not callable(evaluate):
        return {"required": False, "reason": "page_evaluate_unavailable"}
    keywords = self.workflow_config.get("recharge_detection_keywords") or _RECHARGE_GUARD_DEFAULT_KEYWORDS
    try:
        result = evaluate(_RECHARGE_GUARD_SCRIPT, {"keywords": list(keywords)})
    except TypeError:
        result = evaluate(_RECHARGE_GUARD_SCRIPT)
    except Exception as exc:
        self.logger.event("recharge_guard_detection_failed", round_id=round_id, error=str(exc))
        return {"required": False, "reason": "evaluate_failed", "error": str(exc)}
    if not isinstance(result, dict):
        self.logger.event("recharge_guard_detection_failed", round_id=round_id, reason="invalid_result", result=result)
        return {"required": False, "reason": "invalid_result"}
    return result


def _cooldown_allows_recharge_open(self: Any, detection: dict[str, Any]) -> bool:
    cooldown_minutes = float(self.workflow_config.get("recharge_cooldown_minutes") or 0)
    if cooldown_minutes <= 0:
        return True
    key = f"{detection.get('trigger_type') or ''}|{detection.get('keyword') or ''}"
    now = time.time()
    last_opened = getattr(self, "_recharge_guard_last_opened_at", {})
    if not isinstance(last_opened, dict):
        last_opened = {}
    previous = float(last_opened.get(key) or 0)
    if previous and now - previous < cooldown_minutes * 60:
        return False
    last_opened[key] = now
    setattr(self, "_recharge_guard_last_opened_at", last_opened)
    return True


def _open_recharge_page(self: Any, page: Any, recharge_url: str, round_id: int, detection: dict[str, Any]) -> bool:
    if not _cooldown_allows_recharge_open(self, detection):
        self.logger.event(
            "recharge_guard_open_skipped",
            round_id=round_id,
            reason="cooldown",
            recharge_url=recharge_url,
            trigger_type=detection.get("trigger_type", ""),
            keyword=detection.get("keyword", ""),
        )
        return False
    context = getattr(page, "context", None)
    new_page = getattr(context, "new_page", None)
    try:
        if callable(new_page):
            recharge_page = new_page()
            recharge_page.goto(recharge_url, wait_until="domcontentloaded")
        else:
            page.goto(recharge_url, wait_until="domcontentloaded")
        self.logger.event(
            "recharge_page_opened",
            round_id=round_id,
            recharge_url=recharge_url,
            trigger_type=detection.get("trigger_type", ""),
            keyword=detection.get("keyword", ""),
        )
        return True
    except Exception as exc:
        self.logger.event(
            "recharge_page_open_failed",
            round_id=round_id,
            recharge_url=recharge_url,
            error=str(exc),
        )
        return False


def _wait_for_recharge_resolution(self: Any, page: Any, round_id: int, source: str) -> str:
    poll_seconds = max(1, int(self.workflow_config.get("recharge_wait_poll_seconds") or 30))
    timeout_minutes = float(self.workflow_config.get("recharge_wait_timeout_minutes") or 0)
    deadline = time.time() + timeout_minutes * 60 if timeout_minutes > 0 else None
    self.logger.event(
        "recharge_waiting",
        round_id=round_id,
        source=source,
        poll_seconds=poll_seconds,
        timeout_minutes=timeout_minutes,
        message="检测到余额/预算不足，已打开充值页，保持浏览器等待处理",
    )

    while True:
        if deadline is not None and time.time() >= deadline:
            self.logger.event(
                "recharge_wait_timeout",
                round_id=round_id,
                source=source,
                timeout_minutes=timeout_minutes,
                message="充值等待超时，本轮停止",
            )
            return "timeout"
        try:
            page.wait_for_timeout(poll_seconds * 1000)
        except Exception:
            time.sleep(poll_seconds)
        detection = _detect_recharge_required(self, page, round_id)
        if not bool(detection.get("required")):
            self.logger.event(
                "recharge_resolved",
                round_id=round_id,
                source=source,
                message="余额/预算不足提示已消失，本轮停止并等待下一轮",
            )
            return "resolved"


def _handle_recharge_guard_after_filter(self: Any, page: Any, state: Any, filter_keyword: str, source: str) -> bool:
    detection = _detect_recharge_required(self, page, state.round_id)
    if not bool(detection.get("required")):
        self.logger.event(
            "recharge_guard_checked",
            round_id=state.round_id,
            required=False,
            filter_keyword=filter_keyword,
        )
        return False
    recharge_url = str(self.workflow_config.get("recharge_url") or "https://tt-biz-adm.newrate.net/account").strip()
    self.logger.event(
        "recharge_guard_triggered",
        round_id=state.round_id,
        source=source,
        filter_keyword=filter_keyword,
        trigger_type=detection.get("trigger_type", ""),
        keyword=detection.get("keyword", ""),
        text=detection.get("text", ""),
        recharge_url=recharge_url,
    )
    opened = _open_recharge_page(self, page, recharge_url, state.round_id, detection)
    _write_recharge_event_file(
        self,
        round_id=state.round_id,
        source=source,
        detection=detection,
        recharge_url=recharge_url,
        opened=opened,
        note="已打开充值页，本轮停止处理广告" if opened else "检测到需充值，本轮停止处理广告",
    )
    if opened:
        wait_method = getattr(self, "_wait_for_recharge_resolution", None)
        if callable(wait_method):
            wait_method(page, state.round_id, source)
    return True


def should_bulk_close_ad(
    row: Any,
    threshold_usd: float,
    *,
    low_spend_rule_enabled: bool = True,
    allow_unknown_switch: bool = False,
) -> Any:
    rule_row = _bulk_close_status_rule_row(row)
    threshold_decision = should_close_ad(
        rule_row,
        threshold_usd=threshold_usd,
        allow_unknown_switch=allow_unknown_switch,
    )
    if threshold_decision.allowed:
        return threshold_decision

    if not low_spend_rule_enabled:
        return threshold_decision

    spend = float(row.cost_usd or 0)
    follower_cost = float(row.follower_cost_per_11000 or 0)
    low_spend = 0.01 <= spend <= 0.5
    window_floor = float(threshold_usd) - 5
    in_threshold_window = follower_cost > window_floor
    if not (low_spend and in_threshold_window):
        return threshold_decision

    closable_decision = should_close_ad(
        rule_row,
        threshold_usd=0.000001,
        allow_unknown_switch=allow_unknown_switch,
    )
    if not closable_decision.allowed:
        return closable_decision
    return Eligibility(
        True,
        (
            "low_spend_threshold_window: "
            f"spend={spend:.2f}, "
            f"follower_cost={follower_cost:.2f} > threshold_minus_5={window_floor:.2f}"
        ),
    )


def _bulk_close_candidate_floor(threshold_usd: float, low_spend_rule_enabled: bool) -> float:
    threshold = float(threshold_usd or 0)
    if low_spend_rule_enabled:
        return threshold - 5
    return threshold


def _bulk_close_costs_are_descending(costs: list[float]) -> bool:
    if len(costs) < 2:
        return False
    return all(costs[index] >= costs[index + 1] for index in range(len(costs) - 1))


def _bulk_close_actionable_window_status(
    ads: list[Any],
    *,
    threshold_usd: float,
    low_spend_rule_enabled: bool,
    sort_applied: bool,
) -> dict[str, Any]:
    costs = [float(getattr(ad, "follower_cost_per_11000", 0) or 0) for ad in ads]
    floor = _bulk_close_candidate_floor(threshold_usd, low_spend_rule_enabled)
    tail_cost = costs[-1] if costs else None
    costs_descending = _bulk_close_costs_are_descending(costs)
    if not sort_applied:
        covered = False
        reason = "sort_not_confirmed"
    elif not costs_descending:
        covered = False
        reason = "scanned_costs_not_descending"
    elif tail_cost is None:
        covered = False
        reason = "no_scanned_ads"
    elif low_spend_rule_enabled:
        covered = tail_cost <= floor
        reason = "tail_cost_below_low_spend_window" if covered else "tail_cost_still_in_low_spend_window"
    else:
        covered = tail_cost < floor
        reason = "tail_cost_below_threshold" if covered else "tail_cost_still_in_threshold_window"
    return {
        "covered": covered,
        "reason": reason,
        "tail_cost": tail_cost,
        "candidate_floor": floor,
        "costs_descending": costs_descending,
        "sort_applied": sort_applied,
        "low_spend_rule_enabled": low_spend_rule_enabled,
    }


BULK_CLOSE_ALLOWED_STATUS_KEYWORDS = (
    _compiled.RUNNING_STATUS,
    "部分投放受限",
)


def _is_bulk_close_allowed_status(status: str) -> bool:
    text = str(status or "").strip()
    return any(keyword and keyword in text for keyword in BULK_CLOSE_ALLOWED_STATUS_KEYWORDS)


def _bulk_close_status_rule_row(row: Any) -> Any:
    status = str(getattr(row, "status", "") or "")
    if not _is_bulk_close_allowed_status(status):
        return row
    if _compiled.RUNNING_STATUS in status:
        return row
    return types.SimpleNamespace(
        name=getattr(row, "name", ""),
        ad_id=getattr(row, "ad_id", ""),
        status=_compiled.RUNNING_STATUS,
        switch_on=getattr(row, "switch_on", None),
        cost_usd=getattr(row, "cost_usd", 0),
        row_index=getattr(row, "row_index", 0),
        follower_cost_per_11000=getattr(row, "follower_cost_per_11000", 0),
    )


def _evaluate_bulk_close_script_with_navigation_retry(
    self: Any,
    page: Any,
    script: str,
    args: dict[str, Any],
    *,
    round_id: int,
    phase: str,
) -> Any:
    attempts = max(
        1,
        min(5, int(self.workflow_config.get("bulk_close_evaluate_retry_attempts", 3))),
    )
    wait_ms = max(
        100,
        min(5000, int(self.workflow_config.get("bulk_close_evaluate_retry_wait_ms", 800))),
    )
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return page.evaluate(script, args)
        except Exception as exc:
            if not _is_navigation_context_loss(exc):
                raise
            last_error = exc
            self.logger.event(
                "bulk_close_evaluate_retry",
                round_id=round_id,
                phase=phase,
                attempt=attempt,
                max_attempts=attempts,
                error=str(exc),
            )
            if attempt >= attempts:
                break
            try:
                page.wait_for_load_state("domcontentloaded", timeout=3000)
            except Exception:
                pass
            try:
                page.wait_for_timeout(wait_ms)
            except Exception:
                pass
    if last_error is not None:
        raise last_error
    return page.evaluate(script, args)


def _apply_bulk_campaign_filter(self: Any, page: Any, keyword: str, round_id: int) -> bool:
    keyword = str(keyword or "").strip()
    if not keyword:
        self.logger.event("bulk_close_campaign_filter_skipped", round_id=round_id, reason="empty_keyword")
        return False
    result = _evaluate_bulk_close_script_with_navigation_retry(
        self,
        page,
        _BULK_FILTER_CAMPAIGN_SCRIPT,
        {"keyword": keyword},
        round_id=round_id,
        phase="apply_campaign_filter",
    )
    clicked = bool(isinstance(result, dict) and result.get("applied"))
    verify: Any = None
    applied = False
    if clicked:
        try:
            page.keyboard.press("Enter")
        except Exception:
            pass
        try:
            page.wait_for_timeout(int(self.workflow_config.get("bulk_close_filter_refresh_wait_ms", 2000)))
        except Exception:
            pass
        try:
            verify = _evaluate_bulk_close_script_with_navigation_retry(
                self,
                page,
                _BULK_FILTER_CAMPAIGN_VERIFY_SCRIPT,
                {"keyword": keyword},
                round_id=round_id,
                phase="verify_campaign_filter",
            )
            applied = bool(isinstance(verify, dict) and verify.get("selected"))
        except Exception as exc:
            verify = {"selected": False, "error": str(exc)}
    fallback_verified = False
    if clicked and not applied and isinstance(result, dict) and isinstance(verify, dict):
        selected_text = str(result.get("selected_text") or "").strip()
        option_click = result.get("option_click") if isinstance(result.get("option_click"), dict) else {}
        exact_option_clicked = (
            bool(result.get("clicked") or option_click.get("clicked"))
            and result.get("selected_source") == "saved_filter_option"
            and selected_text == keyword
        )
        menu_closed = verify.get("saved_filter_menu_open") is False
        fallback_verified = bool(exact_option_clicked and menu_closed)
        applied = fallback_verified
    self.logger.event(
        "bulk_close_campaign_filter_applied" if applied else "bulk_close_campaign_filter_failed",
        round_id=round_id,
        keyword=keyword,
        result=result,
        verify=verify,
        fallback_verified=fallback_verified,
    )
    return applied


def _visible_follower_costs_are_descending(self: Any, page: Any) -> tuple[bool, list[float]]:
    try:
        rows = list(self._read_ads(page))
    except Exception:
        return False, []
    values = [
        float(getattr(row, "follower_cost_per_11000", 0) or 0)
        for row in rows
    ]
    if len(values) < 2:
        return False, values
    has_positive_metric = any(value > 0 for value in values)
    is_descending = all(values[index] >= values[index + 1] for index in range(len(values) - 1))
    return bool(has_positive_metric and is_descending), values


def _click_descending_sort_option_text(page: Any) -> dict[str, Any]:
    last_error = ""
    for text in DESCENDING_SORT_TEXTS:
        try:
            locator = page.get_by_text(text, exact=True).first
            locator.wait_for(state="visible", timeout=1200)
            locator.click(timeout=1200)
            return {"clicked": True, "text": text, "source": "playwright_text_option"}
        except Exception as exc:
            last_error = str(exc)
    return {"clicked": False, "reason": "descending_option_text_not_visible", "error": last_error}


def _sort_follower_cost_desc_with_real_mouse(self: Any, page: Any, *, round_id: int) -> dict[str, Any]:
    if not hasattr(page, "mouse") or not hasattr(page.mouse, "click"):
        return {"clicked": False, "reason": "page_mouse_unavailable"}
    try:
        points_result = _evaluate_bulk_close_script_with_navigation_retry(
            self,
            page,
            _SORT_COLUMN_MENU_POINTS_BY_TITLE_SCRIPT,
            {"columnTitle": REQUIRED_AD_METRIC_COLUMN},
            round_id=round_id,
            phase="sort_follower_cost_desc_mouse_points",
        )
    except Exception as exc:
        return {"clicked": False, "reason": "menu_points_failed", "error": str(exc)}
    points = points_result.get("points") if isinstance(points_result, dict) else None
    if not points:
        return {"clicked": False, "reason": "menu_points_not_found", "points_result": points_result}
    tried: list[dict[str, Any]] = []
    for point in points[:12]:
        try:
            x = float(point.get("x"))
            y = float(point.get("y"))
        except Exception:
            continue
        try:
            page.mouse.click(x, y)
            try:
                page.wait_for_timeout(500)
            except Exception:
                pass
            option_result = _click_descending_sort_option_text(page)
            tried.append({"point": point, "option_result": option_result})
            if option_result.get("clicked"):
                return {
                    "clicked": True,
                    "source": "playwright_mouse_dropdown_desc_option",
                    "point": point,
                    "option": option_result,
                    "points_result": points_result,
                }
        except Exception as exc:
            tried.append({"point": point, "error": str(exc)})
    return {
        "clicked": False,
        "reason": "playwright_mouse_dropdown_failed",
        "points_result": points_result,
        "tried": tried[-8:],
    }


def _sort_follower_cost_desc(self: Any, page: Any, *, dry_run: bool, round_id: int) -> bool:
    self.logger.event("bulk_close_follower_cost_sort_planned", round_id=round_id, dry_run=dry_run)
    mouse_result = _sort_follower_cost_desc_with_real_mouse(self, page, round_id=round_id)
    if mouse_result.get("clicked"):
        try:
            page.wait_for_timeout(int(self.workflow_config.get("bulk_close_sort_refresh_wait_ms", 1500)))
        except Exception:
            pass
        visible_descending, values = _visible_follower_costs_are_descending(self, page)
        if visible_descending:
            self.logger.event(
                "bulk_close_follower_cost_sort_verified",
                round_id=round_id,
                result=mouse_result,
                values=values,
                attempt=1,
            )
            return True
        self.logger.event(
            "bulk_close_follower_cost_sort_mouse_unverified",
            round_id=round_id,
            result=mouse_result,
            values=values,
        )
    else:
        self.logger.event(
            "bulk_close_follower_cost_sort_mouse_failed",
            round_id=round_id,
            result=mouse_result,
        )
    sort_arg = {
        "columnTitle": REQUIRED_AD_METRIC_COLUMN,
        "descTexts": list(DESCENDING_SORT_TEXTS),
    }
    last_result: Any = None
    direct_toggle_sources = {"column_header_direct_toggle", "column_header_sort_icon"}
    for attempt in range(2):
        result = _evaluate_bulk_close_script_with_navigation_retry(
            self,
            page,
            _SORT_COLUMN_DESC_BY_TITLE_SCRIPT,
            sort_arg,
            round_id=round_id,
            phase="sort_follower_cost_desc",
        )
        last_result = result
        clicked = bool(isinstance(result, dict) and result.get("clicked"))
        source = str(result.get("source") or "") if isinstance(result, dict) else ""
        if clicked:
            try:
                page.wait_for_timeout(int(self.workflow_config.get("bulk_close_sort_refresh_wait_ms", 1500)))
            except Exception:
                pass
            visible_descending, values = _visible_follower_costs_are_descending(self, page)
            if visible_descending:
                self.logger.event(
                    "bulk_close_follower_cost_sort_verified",
                    round_id=round_id,
                    result=result,
                    values=values,
                    attempt=attempt + 1,
                )
                return True
            if source in direct_toggle_sources and attempt == 0:
                self.logger.event(
                    "bulk_close_follower_cost_sort_retry",
                    round_id=round_id,
                    result=result,
                    values=values,
                    reason="direct_toggle_not_descending",
                )
                continue
            self.logger.event(
                "bulk_close_follower_cost_sort_unverified",
                round_id=round_id,
                result=result,
                values=values,
                attempt=attempt + 1,
            )
            return False
        visible_descending, values = _visible_follower_costs_are_descending(self, page)
        if visible_descending:
            self.logger.event(
                "bulk_close_follower_cost_sort_already_descending",
                round_id=round_id,
                values=values,
            )
            return True
        break
    self.logger.event(
        "bulk_close_follower_cost_sort_failed",
        round_id=round_id,
        result=last_result,
    )
    return False


def _bulk_close_ad_key(campaign: Any, adgroup: Any, ad: Any) -> str:
    identity = str(getattr(ad, "ad_id", "") or getattr(ad, "name", "") or "").strip()
    if not identity:
        identity = f"row-{getattr(ad, 'row_index', 0)}|{getattr(ad, 'cost_usd', 0)}|{getattr(ad, 'follower_cost_per_11000', 0)}"
    return f"{campaign.key}|{adgroup.key}|{identity}"


def _bulk_close_detail_row(
    *,
    timestamp: str,
    filter_keyword: str,
    threshold: float,
    ad: Any,
    matched_rule: str,
    close_result: str,
    reason: str,
    error: str = "",
) -> dict[str, Any]:
    return {
        "时间": timestamp,
        "推广系列筛选规则": filter_keyword,
        "用户配置阈值": f"{threshold:.2f}",
        "广告名称": getattr(ad, "name", ""),
        "广告状态": getattr(ad, "status", ""),
        "消耗": f"{float(getattr(ad, 'cost_usd', 0) or 0):.2f}",
        "11000粉成本": f"{float(getattr(ad, 'follower_cost_per_11000', 0) or 0):.2f}",
        "命中规则": matched_rule,
        "是否执行关闭": "是" if close_result in {"closed", "planned"} else "否",
        "关闭结果": close_result,
        "跳过原因": reason if close_result == "skipped" else "",
        "错误信息": error,
    }


def _write_bulk_close_ads_files(
    self: Any,
    *,
    state: Any,
    detail_rows: list[dict[str, Any]],
    round_row: dict[str, Any],
) -> None:
    config = getattr(self, "config", {}) or {}
    log_dir = Path(getattr(self.logger, "log_dir", None) or config.get("log_dir") or "logs")
    detail_path = log_dir / "bulk_close_ads_summary.csv"
    round_path = log_dir / "bulk_close_ads_round_summary.csv"
    try:
        _write_csv_append(
            detail_path,
            [
                "时间",
                "推广系列筛选规则",
                "用户配置阈值",
                "广告名称",
                "广告状态",
                "消耗",
                "11000粉成本",
                "命中规则",
                "是否执行关闭",
                "关闭结果",
                "跳过原因",
                "错误信息",
            ],
            detail_rows,
        )
        _write_csv_append(
            round_path,
            [
                "开始时间",
                "结束时间",
                "筛选关键词",
                "用户配置阈值",
                "是否成功按11000粉成本降序排列",
                "扫描广告数",
                "命中关闭数",
                "成功关闭数",
                "跳过数",
                "失败数",
                "是否疑似漏扫",
                "是否检测到需充值",
                "本轮状态",
            ],
            [round_row],
        )
        self.logger.event(
            "bulk_close_ads_summary_written",
            round_id=state.round_id,
            detail_path=str(detail_path),
            round_path=str(round_path),
            rows=len(detail_rows),
        )
    except Exception as exc:
        self.logger.event(
            "bulk_close_ads_summary_write_failed",
            round_id=state.round_id,
            error=str(exc),
        )


_BULK_CLOSE_AD_TABLE_GUARD_SCRIPT = r"""
() => {
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = window.getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity || 1) > 0;
  };
  const deepElements = (root = document) => {
    const result = [];
    const visit = (node) => {
      if (!node) return;
      if (node.nodeType === Node.ELEMENT_NODE) {
        result.push(node);
        if (node.shadowRoot) visit(node.shadowRoot);
      }
      for (const child of Array.from(node.children || [])) visit(child);
    };
    visit(root.body || root.documentElement || root);
    return result;
  };
  const textOf = (el) => normalize(
    el.innerText || el.textContent || el.getAttribute('aria-label') ||
    el.getAttribute('title') || el.getAttribute('placeholder') || ''
  );
  const texts = deepElements()
    .filter(visible)
    .map(textOf)
    .filter(Boolean)
    .slice(0, 300);
  const totalTexts = texts.filter((text) => /共计\s*\d+\s*个/.test(text));
  const hasAdTotal = totalTexts.some((text) => /共计\s*\d+\s*个广告(?!组)/.test(text));
  const hasCampaignTotal = totalTexts.some((text) => /共计\s*\d+\s*个推广系列/.test(text));
  const hasAdgroupTotal = totalTexts.some((text) => /共计\s*\d+\s*个广告组/.test(text));
  const tabCandidates = deepElements()
    .filter(visible)
    .map((el) => {
      const text = textOf(el);
      const role = normalize(el.getAttribute && el.getAttribute('role'));
      const ariaSelected = normalize(el.getAttribute && el.getAttribute('aria-selected'));
      const classes = normalize(el.className);
      const selected = ariaSelected === 'true' || /active|selected|current|checked/i.test(classes);
      return { text, role, selected, classes };
    })
    .filter((item) => ['推广系列', '广告组', '广告'].includes(item.text));
  const active = tabCandidates.find((item) => item.selected) || null;
  return {
    has_ad_total: hasAdTotal,
    has_campaign_total: hasCampaignTotal,
    has_adgroup_total: hasAdgroupTotal,
    active_tab: active ? active.text : '',
    visible_total_texts: totalTexts.slice(0, 20),
    tab_candidates: tabCandidates.slice(0, 20),
  };
}
"""


def _bulk_close_ad_table_guard_is_ready(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    has_ad_total = bool(result.get("has_ad_total"))
    wrong_level = bool(result.get("has_campaign_total") or result.get("has_adgroup_total"))
    active_tab = str(result.get("active_tab") or "").strip()
    return has_ad_total and not wrong_level and active_tab not in {"推广系列", "广告组"}


def _recover_bulk_close_ads_table_guard(self: Any, page: Any, round_id: int, attempt: int, result: Any) -> None:
    self.logger.event(
        "bulk_close_ad_table_guard_recovering",
        round_id=round_id,
        attempt=attempt,
        result=result,
    )
    try:
        self._click_tab(page, "广告")
    except Exception as exc:
        self.logger.event(
            "bulk_close_ad_table_guard_recovery_click_failed",
            round_id=round_id,
            attempt=attempt,
            error=str(exc),
        )
    try:
        self._wait_for_table(page)
    except Exception as exc:
        self.logger.event(
            "bulk_close_ad_table_guard_recovery_wait_failed",
            round_id=round_id,
            attempt=attempt,
            error=str(exc),
        )
    try:
        page.wait_for_timeout(500)
    except Exception:
        pass


def _assert_bulk_close_ads_table_ready(self: Any, page: Any, round_id: int) -> None:
    evaluate = getattr(page, "evaluate", None)
    if not callable(evaluate):
        return
    try:
        result = evaluate(_BULK_CLOSE_AD_TABLE_GUARD_SCRIPT)
    except Exception as exc:
        self.logger.event(
            "bulk_close_ad_table_guard_failed",
            round_id=round_id,
            reason="evaluate_failed",
            error=str(exc),
        )
        raise WorkflowPauseError("批量关闭广告安全暂停：无法确认当前是否为广告列表，禁止点击开关") from exc

    if not isinstance(result, dict):
        self.logger.event(
            "bulk_close_ad_table_guard_failed",
            round_id=round_id,
            reason="invalid_result",
            result=result,
        )
        raise WorkflowPauseError("批量关闭广告安全暂停：无法确认当前是否为广告列表，禁止点击开关")

    if _bulk_close_ad_table_guard_is_ready(result):
        self.logger.event(
            "bulk_close_ad_table_guard_ready",
            round_id=round_id,
            result=result,
        )
        return

    recovery_attempts = max(
        0,
        min(5, int(self.workflow_config.get("bulk_close_ad_table_guard_recovery_attempts", 2))),
    )
    for attempt in range(1, recovery_attempts + 1):
        _recover_bulk_close_ads_table_guard(self, page, round_id, attempt, result)
        try:
            recovered_result = evaluate(_BULK_CLOSE_AD_TABLE_GUARD_SCRIPT)
        except Exception as exc:
            self.logger.event(
                "bulk_close_ad_table_guard_recovery_evaluate_failed",
                round_id=round_id,
                attempt=attempt,
                error=str(exc),
            )
            continue
        if _bulk_close_ad_table_guard_is_ready(recovered_result):
            self.logger.event(
                "bulk_close_ad_table_guard_recovered",
                round_id=round_id,
                attempts=attempt,
                before=result,
                result=recovered_result,
            )
            self.logger.event(
                "bulk_close_ad_table_guard_ready",
                round_id=round_id,
                result=recovered_result,
            )
            return
        result = recovered_result

    if not _bulk_close_ad_table_guard_is_ready(result):
        self.logger.event(
            "bulk_close_ad_table_guard_failed",
            round_id=round_id,
            reason="not_ad_table",
            result=result,
        )
        raise WorkflowPauseError("批量关闭广告安全暂停：当前未确认进入广告列表，禁止点击开关")


def _bulk_close_wait_after_recovery_scroll(self: Any, page: Any) -> None:
    wait_ms = max(
        200,
        min(5000, int(self.workflow_config.get("bulk_close_scan_recovery_wait_ms", 1200))),
    )
    try:
        page.wait_for_timeout(wait_ms)
    except Exception:
        pass


def _scan_bulk_close_ads_until_complete(
    self: Any,
    page: Any,
    state: Any,
    campaign: Any,
    adgroup: Any,
    *,
    total: int,
) -> tuple[dict[str, Any], int]:
    scanned_ads: dict[str, Any] = {}
    recovery_attempts = 0
    max_recovery_attempts = max(
        3,
        min(80, int(self.workflow_config.get("bulk_close_complete_scan_recovery_attempts", 30))),
    )
    max_scan_iterations = max(
        100,
        min(8000, int(self.workflow_config.get("bulk_close_complete_scan_max_iterations", max(total * 10, 1000)))),
    )

    for iteration in range(1, max_scan_iterations + 1):
        saw_new = False
        for ad in self._read_ads(page):
            key = _bulk_close_ad_key(campaign, adgroup, ad)
            if key in scanned_ads:
                continue
            scanned_ads[key] = ad
            saw_new = True
        if total and len(scanned_ads) >= total:
            self.logger.event(
                "bulk_close_ads_scan_complete",
                round_id=state.round_id,
                scanned=len(scanned_ads),
                total=total,
                recovery_attempts=recovery_attempts,
                iterations=iteration,
            )
            return scanned_ads, recovery_attempts
        if saw_new:
            recovery_attempts = 0
            continue
        if self._scroll_table_down(page, ["鍚嶇О", "鐘舵€?", "骞垮憡 ID", "娑堣€?", REQUIRED_AD_METRIC_COLUMN], state.round_id, "ad"):
            recovery_attempts = 0
            continue
        if self._click_next_page(page, state.round_id, "ad"):
            recovery_attempts = 0
            continue
        if self._force_table_wheel_down(page, state.round_id, "ad"):
            recovery_attempts += 1
            self.logger.event(
                "bulk_close_ads_scan_recovery",
                round_id=state.round_id,
                scanned=len(scanned_ads),
                total=total,
                recovery_attempt=recovery_attempts,
                max_recovery_attempts=max_recovery_attempts,
            )
            if recovery_attempts >= max_recovery_attempts:
                self.logger.event(
                    "bulk_close_ads_bottom_stable",
                    round_id=state.round_id,
                    scanned=len(scanned_ads),
                    total=total,
                    stable_force_scrolls=recovery_attempts,
                )
                return scanned_ads, recovery_attempts
            _bulk_close_wait_after_recovery_scroll(self, page)
            continue
        return scanned_ads, recovery_attempts

    self.logger.event(
        "bulk_close_ads_scan_iteration_limit",
        round_id=state.round_id,
        scanned=len(scanned_ads),
        total=total,
        max_scan_iterations=max_scan_iterations,
    )
    return scanned_ads, recovery_attempts


def _run_bulk_close_ads(self: Any, page: Any, target_url: str, *, dry_run: bool) -> Any:
    self.round_id += 1
    state = PollingRoundState(round_id=self.round_id)
    started_at = datetime.now().isoformat(timespec="seconds")
    filter_keyword = str(self.workflow_config.get("bulk_close_campaign_filter") or "").strip()
    threshold = float(self.workflow_config.get("bulk_close_follower_cost_threshold") or 45)
    low_spend_rule_enabled = bool(self.workflow_config.get("bulk_close_low_spend_rule_enabled", True))
    allow_unknown_switch = bool(self.workflow_config.get("close_when_switch_unknown", False))
    campaign = CampaignRow("批量关闭广告筛选范围", RUNNING_STATUS, True, 0, "bulk_close_ads")
    adgroup = AdGroupRow("广告列表", RUNNING_STATUS, True, 0, "bulk_close_ads")
    detail_rows: list[dict[str, Any]] = []
    matched_count = 0
    closed_count = 0
    skipped_count = 0
    failed_count = 0

    if not filter_keyword:
        self.logger.event(
            "bulk_close_campaign_filter_required",
            round_id=state.round_id,
            reason="empty_keyword",
        )
        raise WorkflowPauseError("批量关闭广告必须配置保存的筛选条件关键词，已停止避免进入全量广告")

    self._assert_allowed_page(page, target_url)
    self.logger.event(
        "bulk_close_ads_started",
        round_id=state.round_id,
        dry_run=dry_run,
        filter_keyword=filter_keyword,
        threshold=threshold,
        low_spend_rule_enabled=low_spend_rule_enabled,
    )
    self._wait_for_table(page)
    self._ensure_column_preset(page, "中视频预设选项", state.round_id)
    self._click_tab(page, "推广系列")
    self._wait_for_table(page)
    if filter_keyword and not self._apply_bulk_campaign_filter(page, filter_keyword, state.round_id):
        raise WorkflowPauseError(f"未选中保存的筛选条件: {filter_keyword}")
    if _handle_recharge_guard_after_filter(self, page, state, filter_keyword, "bulk_close_ads"):
        ended_at = datetime.now().isoformat(timespec="seconds")
        _write_bulk_close_ads_files(
            self,
            state=state,
            detail_rows=detail_rows,
            round_row={
                "开始时间": started_at,
                "结束时间": ended_at,
                "筛选关键词": filter_keyword,
                "用户配置阈值": f"{threshold:.2f}",
                "是否成功按11000粉成本降序排列": "否",
                "扫描广告数": 0,
                "命中关闭数": 0,
                "成功关闭数": 0,
                "跳过数": 0,
                "失败数": 0,
                "是否疑似漏扫": "否",
                "是否检测到需充值": "是",
                "本轮状态": "已打开充值页，停止处理广告",
            },
        )
        self.logger.event(
            "bulk_close_ads_finished",
            round_id=state.round_id,
            scanned_ads=0,
            matched_ads=0,
            closed_ads=0,
            skipped_ads=0,
            failed_ads=0,
            suspected_missing=False,
            recharge_required=True,
        )
        return state
    self._click_tab(page, "广告")
    self._wait_for_table(page)
    self._assert_bulk_close_ads_table_ready(page, state.round_id)
    self._ensure_column_preset(page, "中视频预设选项", state.round_id)
    self._assert_required_ad_metric_column_visible(page, state.round_id)
    sort_applied = self._sort_follower_cost_desc(page, dry_run=dry_run, round_id=state.round_id)
    if not sort_applied:
        self.logger.event(
            "bulk_close_follower_cost_sort_required",
            round_id=state.round_id,
            message="11000粉成本降序未确认，已停止本轮，禁止未降序时执行关闭",
        )
        raise WorkflowPauseError("批量关闭广告必须先确认 11000粉成本降序，已停止本轮")
    self._assert_bulk_close_ads_table_ready(page, state.round_id)
    total = self._read_table_total(page, "广告")
    seen: set[str] = set()
    scanned_ads: list[Any] = []
    stable_bottom_force_scrolls = 0
    max_stable_bottom_force_scrolls = max(
        3,
        min(80, int(self.workflow_config.get("bulk_close_complete_scan_recovery_attempts", 30))),
    )

    while True:
        saw_new = False
        for ad in self._read_ads(page):
            key = _bulk_close_ad_key(campaign, adgroup, ad)
            if key in seen:
                continue
            seen.add(key)
            scanned_ads.append(ad)
            saw_new = True
            decision = should_bulk_close_ad(
                ad,
                threshold_usd=threshold,
                low_spend_rule_enabled=low_spend_rule_enabled,
                allow_unknown_switch=allow_unknown_switch,
            )
            timestamp = datetime.now().isoformat(timespec="seconds")
            if decision.allowed:
                matched_count += 1
                if dry_run:
                    state.mark_ad_checked(key)
                    self.logger.event(
                        "bulk_close_ad_planned",
                        round_id=state.round_id,
                        ad_name=ad.name,
                        ad_id=ad.ad_id,
                        cost_usd=ad.cost_usd,
                        follower_cost_per_11000=ad.follower_cost_per_11000,
                        reason=decision.reason,
                    )
                    detail_rows.append(
                        _bulk_close_detail_row(
                            timestamp=timestamp,
                            filter_keyword=filter_keyword,
                            threshold=threshold,
                            ad=ad,
                            matched_rule=decision.reason,
                            close_result="planned",
                            reason="dry_run",
                        )
                    )
                    continue
                try:
                    self._assert_bulk_close_ads_table_ready(page, state.round_id)
                    self._close_ad(page, state, campaign, adgroup, ad)
                    closed_count += 1
                    detail_rows.append(
                        _bulk_close_detail_row(
                            timestamp=timestamp,
                            filter_keyword=filter_keyword,
                            threshold=threshold,
                            ad=ad,
                            matched_rule=decision.reason,
                            close_result="closed",
                            reason="",
                        )
                    )
                except Exception as exc:
                    failed_count += 1
                    state.mark_ad_checked(key)
                    self.logger.event(
                        "bulk_close_ad_failed",
                        round_id=state.round_id,
                        ad_name=ad.name,
                        ad_id=ad.ad_id,
                        error=str(exc),
                    )
                    detail_rows.append(
                        _bulk_close_detail_row(
                            timestamp=timestamp,
                            filter_keyword=filter_keyword,
                            threshold=threshold,
                            ad=ad,
                            matched_rule=decision.reason,
                            close_result="failed",
                            reason="",
                            error=str(exc),
                        )
                    )
                continue

            skipped_count += 1
            state.mark_ad_checked(key)
            self.logger.event(
                "bulk_close_ad_skipped",
                round_id=state.round_id,
                ad_name=ad.name,
                ad_id=ad.ad_id,
                cost_usd=ad.cost_usd,
                follower_cost_per_11000=ad.follower_cost_per_11000,
                reason=decision.reason,
            )
            detail_rows.append(
                _bulk_close_detail_row(
                    timestamp=timestamp,
                    filter_keyword=filter_keyword,
                    threshold=threshold,
                    ad=ad,
                    matched_rule="",
                    close_result="skipped",
                    reason=decision.reason,
                )
            )

        if total and len(seen) >= total:
            break
        if saw_new:
            stable_bottom_force_scrolls = 0
            continue
        if self._scroll_table_down(page, ["名称", "状态", "广告 ID", "消耗", REQUIRED_AD_METRIC_COLUMN], state.round_id, "ad"):
            stable_bottom_force_scrolls = 0
            continue
        if self._click_next_page(page, state.round_id, "ad"):
            stable_bottom_force_scrolls = 0
            continue
        if self._force_table_wheel_down(page, state.round_id, "ad"):
            stable_bottom_force_scrolls += 1
            if stable_bottom_force_scrolls >= max_stable_bottom_force_scrolls:
                self.logger.event(
                    "bulk_close_ads_bottom_stable",
                    round_id=state.round_id,
                    scanned=len(seen),
                    total=total,
                    stable_force_scrolls=stable_bottom_force_scrolls,
                )
                break
            continue
        break

    suspected_missing = bool(total and len(seen) < total)
    actionable_window_complete = False
    actionable_window_status: dict[str, Any] | None = None
    if suspected_missing:
        actionable_window_status = _bulk_close_actionable_window_status(
            scanned_ads,
            threshold_usd=threshold,
            low_spend_rule_enabled=low_spend_rule_enabled,
            sort_applied=sort_applied,
        )
        actionable_window_complete = bool(actionable_window_status.get("covered"))
        if actionable_window_complete:
            self.logger.event(
                "bulk_close_ads_actionable_window_complete",
                round_id=state.round_id,
                scanned=len(seen),
                total=total,
                **actionable_window_status,
            )
            suspected_missing = False
    if suspected_missing:
        self.logger.event(
            "bulk_close_ads_scan_incomplete",
            round_id=state.round_id,
            scanned=len(seen),
            total=total,
            actionable_window=actionable_window_status,
        )
    ended_at = datetime.now().isoformat(timespec="seconds")
    _write_bulk_close_ads_files(
        self,
        state=state,
        detail_rows=detail_rows,
        round_row={
            "开始时间": started_at,
            "结束时间": ended_at,
            "筛选关键词": filter_keyword,
            "用户配置阈值": f"{threshold:.2f}",
            "是否成功按11000粉成本降序排列": "是" if sort_applied else "否",
            "扫描广告数": len(seen),
            "命中关闭数": matched_count,
            "成功关闭数": closed_count,
            "跳过数": skipped_count,
            "失败数": failed_count,
            "是否疑似漏扫": "是" if suspected_missing else "否",
            "本轮状态": (
                "可关闭成本范围已完整覆盖"
                if actionable_window_complete
                else ("扫描未完整" if suspected_missing else "正常完成")
            ),
        },
    )
    if suspected_missing:
        self.logger.event(
            "bulk_close_ads_incomplete",
            round_id=state.round_id,
            scanned_ads=len(seen),
            total_ads=total,
            matched_ads=matched_count,
            closed_ads=closed_count,
            skipped_ads=skipped_count,
            failed_ads=failed_count,
        )
        raise WorkflowPauseError(f"批量关闭广告扫描未完整: scanned={len(seen)} total={total}")
    self.logger.event(
        "bulk_close_ads_finished",
        round_id=state.round_id,
        scanned_ads=len(seen),
        matched_ads=matched_count,
        closed_ads=closed_count,
        skipped_ads=skipped_count,
        failed_ads=failed_count,
        suspected_missing=suspected_missing,
        total_ads=total,
        actionable_window_complete=actionable_window_complete,
    )
    return state


_compiled.TikTokAdsWorkflow._copy_original_adgroups_for_campaign = _copy_original_adgroups_for_campaign
_compiled.TikTokAdsWorkflow._apply_bulk_campaign_filter = _apply_bulk_campaign_filter
_compiled.TikTokAdsWorkflow._sort_follower_cost_desc = _sort_follower_cost_desc
_compiled.TikTokAdsWorkflow._assert_bulk_close_ads_table_ready = _assert_bulk_close_ads_table_ready
_compiled.TikTokAdsWorkflow._detect_recharge_required = _detect_recharge_required
_compiled.TikTokAdsWorkflow._wait_for_recharge_resolution = _wait_for_recharge_resolution
_compiled.TikTokAdsWorkflow._handle_recharge_guard_after_filter = _handle_recharge_guard_after_filter
_compiled.TikTokAdsWorkflow.run_bulk_close_ads = _run_bulk_close_ads
_compiled.should_bulk_close_ad = should_bulk_close_ad
_compiled.TikTokAdsWorkflow.run_copy_original_adgroups = _run_copy_original_adgroups_with_empty_recovery
_compiled.TikTokAdsWorkflow.run_copy_top3_adgroups = _run_copy_original_adgroups_with_empty_recovery

for _name, _value in vars(_compiled).items():
    if _name in {"__builtins__", "__cached__", "__file__", "__loader__", "__name__", "__package__", "__spec__"}:
        continue
    globals()[_name] = _value


class _WorkflowProxyModule(types.ModuleType):
    def __setattr__(self, name: str, value: Any) -> None:
        super().__setattr__(name, value)
        if hasattr(_compiled, name):
            setattr(_compiled, name, value)


sys.modules[__name__].__class__ = _WorkflowProxyModule
