'use client';

import { useState } from 'react';
import { buildExternalBrowserUrl, type InAppBrowserName } from '../lib/inAppBrowser';

type Props = { browser: InAppBrowserName };

// アプリ内ブラウザでは開けないことを伝え、ブラウザアプリで開き直してもらう案内。
// 入口: app/cloth-sim/page.tsx(アプリ内ブラウザと判定したときだけ、ClothSimulator の代わりに表示する)
export default function InAppBrowserNotice({ browser }: Props) {
  const [copied, setCopied] = useState(false);
  const externalUrl = buildExternalBrowserUrl(window.location.href, browser);

  return (
    <div className="flex h-full w-full items-center justify-center p-6">
      <div className="w-full max-w-sm rounded-2xl bg-slate-800 p-6 text-center shadow-xl">
        <h1 className="mb-3 text-lg font-bold">ブラウザアプリで開いてください</h1>
        <p className="mb-4 text-sm leading-relaxed text-slate-300">
          {browser} のアプリ内ブラウザでは、スカートシミュレータ(3D 表示)が正しく動きません。
          Safari や Chrome などのブラウザアプリで、開き直してください。
        </p>
        {browser === 'LINE' && (
          <a
            href={externalUrl}
            className="mb-3 block rounded-lg bg-pink-500 px-4 py-2 text-sm font-semibold text-white"
          >
            標準のブラウザで開く
          </a>
        )}
        <button
          type="button"
          onClick={() => copyUrl(window.location.href, () => setCopied(true))}
          className="block w-full rounded-lg bg-slate-700 px-4 py-2 text-sm font-semibold text-slate-100"
        >
          {copied ? 'URL をコピーしました' : 'URL をコピーする'}
        </button>
        <p className="mt-3 text-xs text-slate-400">
          コピーした URL を、Safari や Chrome のアドレス欄に貼り付けて開いてください。
        </p>
      </div>
    </div>
  );
}

function copyUrl(url: string, onCopied: () => void) {
  navigator.clipboard?.writeText(url).then(onCopied, () => window.prompt('URL をコピーしてください', url));
}
