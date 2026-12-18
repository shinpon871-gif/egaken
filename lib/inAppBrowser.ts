// アプリ内ブラウザ(LINE・Instagram など)の判定。
// これらは WebGL・大きなファイルの読み込みに制限があり、スカートシミュレータが開けないことがある。

export type InAppBrowserName = 'LINE' | 'Instagram' | 'Facebook' | 'X' | 'WeChat' | 'TikTok' | 'Snapchat';

const IN_APP_BROWSER_PATTERNS: ReadonlyArray<{ name: InAppBrowserName; pattern: RegExp }> = [
  { name: 'LINE', pattern: /\bLine\//i },
  { name: 'Instagram', pattern: /Instagram/i },
  { name: 'Facebook', pattern: /FBAN|FBAV|FB_IAB/i },
  { name: 'X', pattern: /Twitter/i },
  { name: 'WeChat', pattern: /MicroMessenger/i },
  { name: 'TikTok', pattern: /musical_ly|BytedanceWebview|TikTok/i },
  { name: 'Snapchat', pattern: /Snapchat/i },
];

/** User-Agent からアプリ内ブラウザ名を返す。通常のブラウザなら null。 */
export function detectInAppBrowser(userAgent: string): InAppBrowserName | null {
  const matched = IN_APP_BROWSER_PATTERNS.find(({ pattern }) => pattern.test(userAgent));
  return matched ? matched.name : null;
}

/** LINE は、URL に openExternalBrowser=1 を付けると端末の標準ブラウザで開き直せる。 */
export function buildExternalBrowserUrl(url: string, browser: InAppBrowserName): string {
  if (browser !== 'LINE') return url;
  const parsed = new URL(url);
  parsed.searchParams.set('openExternalBrowser', '1');
  return parsed.toString();
}
