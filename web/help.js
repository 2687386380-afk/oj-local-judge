'use strict';

/* ==================== 「? 说明 & 反馈」弹窗（纯 DOM 渲染） ==================== */

(function () {
  const ISSUES_URL = 'https://github.com/2687386380-afk/oj-local-judge/issues';
  const HOME_URL = 'https://zhuoyixie.com';
  const MAIL = '2687386380@qq.com';

  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  };

  const keys = (...labels) => {
    const span = el('span', 'help-keys');
    for (const label of labels) span.append(el('kbd', '', label));
    return span;
  };

  const item = (...parts) => {
    const li = el('li');
    for (const part of parts) li.append(part);
    return li;
  };

  const link = (href, text, blank) => {
    const a = el('a', 'help-link', text);
    a.setAttribute('href', href);
    if (blank) {
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    }
    return a;
  };

  function buildBody(body) {
    const quick = el('section', 'help-sec');
    quick.append(el('h3', 'help-h', '30 秒快速上手'));
    const steps = el('ol', 'help-steps');
    steps.append(
      item('建题 / 编辑题面：支持实时预览与离线 LaTeX 公式'),
      item('写代码：智能补全 + 括号引号自动配对'),
      item(keys('Ctrl', 'Enter'), ' 自测，', keys('Ctrl', 'Shift', 'Enter'),
        ' 提交看逐测例首差异行'),
      item('机试模拟与 Web 对拍：抓到反例一键入库成测例'),
      item(keys('Alt', 'Z'), ' / ', keys('Alt', 'J'), ' 分屏免鼠标操作'),
    );
    quick.append(steps);

    const about = el('section', 'help-sec');
    about.append(el('h3', 'help-h', '定位与声明'));
    about.append(el('p', 'help-p',
      '需求定义与验收由 Zhuoyi Xie 主导，多 Agent 协作构建；'
      + '零第三方依赖、纯本机运行、绝不内置真题题解。'));

    const feedback = el('section', 'help-sec');
    feedback.append(el('h3', 'help-h', '反馈与探讨'));
    const list = el('ul', 'help-list');

    const issuesRow = el('li', 'help-row');
    issuesRow.append(el('span', 'help-label', 'GitHub Issues：'),
      link(ISSUES_URL, ISSUES_URL, true));

    const mailRow = el('li', 'help-row');
    const copyBtn = el('button', 'mini help-copy', '复制');
    copyBtn.type = 'button';
    copyBtn.addEventListener('click', () => {
      copyWithFeedback(copyBtn, MAIL, '复制');
    });
    mailRow.append(el('span', 'help-label', '邮箱交流：'),
      link('mailto:' + MAIL, MAIL, false), copyBtn);

    const homeRow = el('li', 'help-row');
    homeRow.append(el('span', 'help-label', '作者主页：'),
      link(HOME_URL, HOME_URL, true));

    list.append(issuesRow, mailRow, homeRow);
    feedback.append(list);

    body.append(quick, about, feedback);
  }

  function init() {
    const trigger = document.getElementById('btn-help');
    const modal = document.getElementById('help-modal');
    const body = document.getElementById('help-body');
    const closeBtn = document.getElementById('help-close');
    if (!trigger || !modal || !body || !closeBtn) return;

    buildBody(body);

    const open = () => {
      modal.hidden = false;
      closeBtn.focus();
    };
    const close = () => {
      modal.hidden = true;
      trigger.focus();
    };

    trigger.addEventListener('click', open);
    closeBtn.addEventListener('click', close);
    modal.addEventListener('click', (e) => {
      if (e.target === modal) close();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && !modal.hidden) close();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
