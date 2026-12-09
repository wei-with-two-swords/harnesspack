import { type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ThemeSwitcher } from './ThemeSwitcher';
import { LangSwitcher } from './LangSwitcher';
import { BackToTop } from './BackToTop';
import { useI18n } from '../lib/i18n';

function Logo({ size = 28 }: { size?: number }) {
  return (
    <img
      src="/favicon-64.png"
      alt=""
      aria-hidden="true"
      width={size}
      height={size}
      className="flex-shrink-0 hp-brand-logo"
    />
  );
}

const FOOTER = [
  { to: '/about', key: 'footer.about' },
  { to: '/changelog', key: 'footer.changelog' },
  { to: '/compare', key: 'footer.compare' },
  { to: '/subscribe', key: 'footer.digest' },
];

const FRIEND_LINKS = [
  { label: 'DeepSeek', href: 'https://www.deepseek.com/' },
  { label: 'DeepSeek AI', href: 'https://github.com/deepseek-ai' },
  { label: 'DSH Market', href: 'https://dshmarket.com' },
  { label: 'DeepSeek1024', href: 'https://deepseek1024.com/' },
  { label: 'WorkBuddy', href: 'https://www.workbuddy.cn/' },
  { label: 'awesome-dsh-plugin', href: 'https://github.com/awesome-dsh-plugin/awesome-dsh-plugin' },
  { label: 'HarnessPack', href: 'https://github.com/wei-with-two-swords/harnesspack' },
];

export default function Layout({ children }: { children: ReactNode }) {
  const { t } = useI18n();

  return (
    <div className="d-flex flex-column min-vh-100">
      <header>
        <nav className="navbar hp-navbar">
          <div className="container">
            <Link to="/" className="navbar-brand">
              <Logo />
              <span>HarnessPack</span>
            </Link>

            <div className="d-flex align-items-center gap-2" style={{ marginLeft: 'auto' }}>
              <LangSwitcher />
              <ThemeSwitcher />
            </div>
          </div>
        </nav>
      </header>

      <main className="container flex-grow-1 py-4 lg:py-5">{children}</main>

      <footer className="hp-footer py-4 mt-auto">
        <div className="container footer-inner">
          <div className="footer-brand">
            <Logo size={64} />
            <div className="footer-brand-text">
              <span className="footer-brand-name">HarnessPack</span>
              <span className="footer-disclaimer">{t('footer.disclaimer')}</span>
              <span className="footer-note">{t('footer.note')}</span>
            </div>
          </div>
          <div className="footer-links footer-nav fs-xs fg-secondary">
            {FOOTER.map((item) => (
              <Link key={item.to} to={item.to} className="text-decoration-none">{t(item.key)}</Link>
            ))}
            <a href="/sitemap.xml" className="text-decoration-none">{t('footer.sitemap')}</a>
            <a href="/feed.xml" className="text-decoration-none">{t('footer.feed')}</a>
          </div>
          <div className="footer-links footer-related fs-xs fg-secondary">
            <span className="footer-related-label">{t('footer.related')}</span>
            {FRIEND_LINKS.map((item) => (
              <a key={item.href} href={item.href} target="_blank" rel="noreferrer" className="text-decoration-none">
                {item.label}
              </a>
            ))}
          </div>
        </div>
      </footer>
      <BackToTop />
    </div>
  );
}
