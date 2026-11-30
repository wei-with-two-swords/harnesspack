import { Link, useLocation } from 'react-router-dom';
import { Trophy } from 'lucide-react';
import type { AchievementItem, AchievementKind } from '../types';
import { formatCompact } from '../lib/format';
import { categoryDescription, categoryLabel, useI18n } from '../lib/i18n';
import { Avatar } from './RankTable';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function periodLabel(period: string | undefined, lang: 'en' | 'zh'): string {
  if (!period) return '';
  if (!period.includes('-')) return lang === 'zh' ? `${period}年` : period;
  const [year, month] = period.split('-');
  const index = Number(month) - 1;
  if (index < 0 || index > 11) return period;
  return lang === 'zh' ? `${year}年${index + 1}月` : `${MONTHS[index]} ${year}`;
}

/** Five-column champion list: period / plugin / category / result / badge. */
export function AchievementTable({
  items,
  kind,
}: {
  items: AchievementItem[];
  kind: AchievementKind;
}) {
  const { t, lang } = useI18n();
  const location = useLocation();
  const fromHome = location.pathname === '/' ? location.search : '';
  const isDownload = kind.startsWith('download');
  const resultLabel = isDownload ? t('table.downloadGain') : t('table.starGain');

  return (
    <div className="achievement-table">
      <div className="achievement-head achievement-grid fs-xs fg-secondary">
        <span>{t('table.period')}</span>
        <span>{t('table.plugin')}</span>
        <span>{t('table.category')}</span>
        <span>{resultLabel}</span>
        <span>{t('table.champion')}</span>
      </div>
      <ul className="list-group list-group-flush">
        {items.map((item) => (
          <li
            key={`${item.period}-${item.slug}`}
            className="achievement-row list-group-item p-0"
          >
            <div className="achievement-body achievement-grid">
              <span className="achievement-period num">{periodLabel(item.period, lang)}</span>
              <Link
                to={`/plugins/${item.slug}`}
                state={{ from: fromHome }}
                className="achievement-plugin"
              >
                <Avatar owner={item.owner} />
                <span className="rank-main">
                  <span className="rank-name">
                    <strong className="truncate">{item.name}</strong>
                    <span className="rank-owner">{item.owner}/{item.repo}</span>
                  </span>
                  {item.description ? <span className="rank-desc">{item.description}</span> : null}
                </span>
              </Link>
              <span className="achievement-category">
                {item.category ? (
                  <span
                    className="badge badge-subtle theme-secondary"
                    title={categoryDescription(lang, item.category)}
                  >
                    {categoryLabel(lang, item.category)}
                  </span>
                ) : null}
              </span>
              <span className="achievement-value num">
                {formatCompact(item.metric, lang)}
                <small>{resultLabel}</small>
              </span>
              <span className="achievement-badge" title={t('table.champion')}>
                <Trophy aria-hidden="true" size={14} />
                {t('table.champion')}
              </span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
