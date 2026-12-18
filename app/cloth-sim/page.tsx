'use client';

import { useSyncExternalStore } from 'react';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import InAppBrowserNotice from '../../components/InAppBrowserNotice';
import { detectInAppBrowser, type InAppBrowserName } from '../../lib/inAppBrowser';

// アプリ内ブラウザでは読み込まない(読み込むと、モジュール先頭の preload で重い 3D データの取得が始まる)
const ClothSimulator = dynamic(() => import('../../components/ClothSimulator'), { ssr: false });

const subscribeNothing = () => () => {};
const detectOnClient = (): InAppBrowserName | null => detectInAppBrowser(navigator.userAgent);
const beforeDetection = (): undefined => undefined;

export default function ClothSimPage() {
  // undefined=判定前(サーバー描画中。読み込みを始めない)、null=通常のブラウザ、名前=アプリ内ブラウザ
  const inAppBrowser = useSyncExternalStore(subscribeNothing, detectOnClient, beforeDetection);

  return (
    <main className="w-full h-dvh bg-slate-950 text-slate-100">
      <div className="relative w-full h-full">
        {inAppBrowser === null && <ClothSimulator />}
        {inAppBrowser && <InAppBrowserNotice browser={inAppBrowser} />}
        {/* メインメニュー(ホーム)へ戻るリンク */}
        <Link
          href="/home"
          className="absolute bottom-3 left-3 z-50 portrait:max-md:bottom-auto portrait:max-md:top-3 rounded-lg bg-slate-800/80 px-3 py-1.5 text-sm font-semibold text-slate-100 shadow-md transition hover:bg-slate-700"
        >
          ← メインメニュー
        </Link>
      </div>
    </main>
  );
}
