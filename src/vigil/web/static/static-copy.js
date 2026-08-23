(() => {
  const brand = () => (window.VIGILBrand && window.VIGILBrand.name) || "VIGIL";
  const copy = {
    ja: {
      '.stage-context-kicker': '\u30e9\u30a4\u30d6\u30b3\u30f3\u30c6\u30ad\u30b9\u30c8',
      '.stage-context-signal': '\u30aa\u30f3\u30e9\u30a4\u30f3',
      '.stage-context-caption': '\u73fe\u5728\u306e\u30eb\u30fc\u30d7',
      '.settings-hero .eyebrow': `${brand()} / \u30b3\u30f3\u30c8\u30ed\u30fc\u30eb\u30bb\u30f3\u30bf\u30fc`,
      '#model-mode-title': '\u30e2\u30c7\u30eb\u30eb\u30fc\u30c6\u30a3\u30f3\u30b0',
      '#modelModeTitle': '\u5358\u4e00\u30e2\u30c7\u30eb',
      '#modelModeDescription': '\u9078\u629e\u3057\u305f1\u3064\u306e\u30e2\u30c7\u30eb\u3092\u3059\u3079\u3066\u306e\u51e6\u7406\u3067\u4f7f\u7528\u3057\u307e\u3059\u3002',
      '.model-mode-toggle > span': '\u81ea\u52d5\u5207\u308a\u66ff\u3048',
      '.provider-security-card h3': '\u8a8d\u8a3c\u60c5\u5831\u306e\u5b89\u5168\u6027',
      '.provider-security-card p': '\u30d7\u30ed\u30d0\u30a4\u30c0\u30fc\u3092\u4fdd\u5b58\u3059\u308b\u3068\u304d\u3060\u3051\u30ad\u30fc\u3092\u8981\u6c42\u3057\u307e\u3059\u3002\u65e2\u5b58\u306e\u30ad\u30fc\u3092\u5909\u66f4\u3057\u306a\u3044\u5834\u5408\u306f\u7a7a\u6b04\u306e\u307e\u307e\u306b\u3057\u3066\u304f\u3060\u3055\u3044\u3002',
      '.provider-security-card li:nth-child(1)': '\u4fdd\u5b58\u5f8c\u306f\u8868\u793a\u3055\u308c\u307e\u305b\u3093',
      '.provider-security-card li:nth-child(2)': 'config.yaml\u306b\u306f\u30b3\u30d4\u30fc\u3055\u308c\u307e\u305b\u3093',
      '.provider-security-card li:nth-child(3)': '\u30ad\u30fc\u3092\u524a\u9664\u3057\u3066\u63a5\u7d9a\u3092\u89e3\u9664',
      '#notifications .eyebrow': '05 / \u901a\u77e5',
      '#shortcuts .shortcut-list': ''
    },
    zh: {
      '.stage-context-kicker': '\u5b9e\u65f6\u4e0a\u4e0b\u6587',
      '.stage-context-signal': '\u5728\u7ebf',
      '.stage-context-caption': '\u5f53\u524d\u5faa\u73af',
      '.settings-hero .eyebrow': `${brand()} / \u63a7\u5236\u4e2d\u5fc3`,
      '#model-mode-title': '\u6a21\u578b\u8def\u7531',
      '#modelModeTitle': '\u5355\u4e00\u6a21\u578b',
      '#modelModeDescription': '\u6240\u6709\u64cd\u4f5c\u90fd\u4f7f\u7528\u6240\u9009\u7684\u4e00\u4e2a\u6a21\u578b\u3002',
      '.model-mode-toggle > span': '\u81ea\u52a8\u5207\u6362',
      '.provider-security-card h3': '\u51ed\u636e\u5b89\u5168',
      '.provider-security-card p': '\u4ec5\u5728\u4fdd\u5b58\u63d0\u4f9b\u5546\u65f6\u8bf7\u6c42\u5bc6\u94a5\u3002\u82e5\u8981\u4fdd\u7559\u73b0\u6709\u5bc6\u94a5\uff0c\u8bf7\u7559\u7a7a\u3002',
      '.provider-security-card li:nth-child(1)': '\u4fdd\u5b58\u540e\u4e0d\u4f1a\u663e\u793a',
      '.provider-security-card li:nth-child(2)': '\u4e0d\u4f1a\u590d\u5236\u5230 config.yaml',
      '.provider-security-card li:nth-child(3)': '\u5220\u9664\u5bc6\u94a5\u4ee5\u65ad\u5f00\u8fde\u63a5',
      '#notifications .eyebrow': '05 / \u901a\u77e5',
      '#shortcuts .shortcut-list': ''
    }
  };
  const apply = () => {
    const dict = copy[document.documentElement.lang];
    if (!dict) return;
    Object.entries(dict).forEach(([selector, value]) => {
      if (!value) return;
      document.querySelectorAll(selector).forEach((element) => { element.textContent = value; });
    });
  };
  addEventListener('DOMContentLoaded', () => { apply(); setInterval(apply, 250); });
})();
