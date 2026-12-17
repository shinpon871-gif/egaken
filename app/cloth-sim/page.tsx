'use client';

import Link from 'next/link';
import ClothSimulator from '../../components/ClothSimulator';

export default function ClothSimPage() {
  return (
    <main className="w-full h-dvh bg-slate-950 text-slate-100">
      <div className="relative w-full h-full">
        <ClothSimulator />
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
