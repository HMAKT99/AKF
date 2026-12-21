import { useState, useEffect } from 'react';

const GITHUB_REPO = 'HMAKT99/AKF';
const NPM_PACKAGE = 'akf-format';

interface Stats {
  stars: number;
  npmDownloads: number;
  pypiDownloads: number | null;
}

function formatNumber(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return n.toLocaleString();
}

function StatItem({ icon, value, label }: { icon: React.ReactNode; value: string; label: string }) {
  return (
    <div className="flex flex-col items-center gap-1 px-5 py-3 min-w-[100px]">
      <span className="text-accent">{icon}</span>
      <span className="text-2xl font-bold text-text-primary tabular-nums">{value}</span>
      <span className="text-xs text-text-tertiary whitespace-nowrap">{label}</span>
    </div>
  );
}

export default function GitHubStats() {
  const [stats, setStats] = useState<Stats | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function fetchStats() {
      try {
        const [ghRes, npmRes, pypiRes] = await Promise.allSettled([
          fetch(`https://api.github.com/repos/${GITHUB_REPO}`),
          fetch(`https://api.npmjs.org/downloads/point/last-month/${NPM_PACKAGE}`),
          fetch('/api/pypi-downloads'),
        ]);

        if (cancelled) return;

        const json = async (r: PromiseSettledResult<Response>) =>
          r.status === 'fulfilled' && r.value.ok ? r.value.json() : null;
        const [gh, npm, pypi] = await Promise.all([json(ghRes), json(npmRes), json(pypiRes)]);

        setStats({
          stars: gh?.stargazers_count ?? 0,
          npmDownloads: npm?.downloads ?? 0,
          pypiDownloads: typeof pypi?.lastMonth === 'number' ? pypi.lastMonth : null,
        });
      } catch {
        // Stats are non-critical — fail silently
      }
    }

    fetchStats();
    return () => { cancelled = true; };
  }, []);

  const download = (
    <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
    </svg>
  );

  if (!stats) {
    return (
      <div className="flex justify-center py-6">
        <div className="grid grid-cols-3 gap-4 rounded-2xl border border-border-subtle bg-surface-raised px-6 py-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="flex flex-col items-center gap-2 px-5 py-3">
              <div className="w-5 h-5 rounded bg-border-subtle animate-pulse" />
              <div className="w-12 h-7 rounded bg-border-subtle animate-pulse" />
              <div className="w-16 h-3 rounded bg-border-subtle animate-pulse" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-center py-6">
      <div className="grid grid-cols-3 gap-0 rounded-2xl border border-border-subtle bg-surface-raised px-2 py-2">
        <StatItem icon={download} value={formatNumber(stats.npmDownloads)} label="npm Downloads/mo" />
        <StatItem
          icon={download}
          value={stats.pypiDownloads === null ? '—' : formatNumber(stats.pypiDownloads)}
          label="PyPI Downloads/mo"
        />
        <StatItem
          icon={
            <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
              <path d="M12 .587l3.668 7.568L24 9.306l-6 5.848 1.416 8.259L12 19.446l-7.416 3.967L6 15.154 0 9.306l8.332-1.151z" />
            </svg>
          }
          value={formatNumber(stats.stars)}
          label="GitHub Stars"
        />
      </div>
    </div>
  );
}
