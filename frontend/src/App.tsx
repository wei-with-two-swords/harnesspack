import { lazy, Suspense, useEffect, useRef } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { HOME_POS_KEY } from './lib/homePosition';
import Layout from './components/Layout';
import Home from './pages/Home';
import { Loading } from './components/States';

// Route-level code splitting: the landing page stays in the main bundle,
// everything else loads on demand.
const PluginDetail = lazy(() => import('./pages/PluginDetail'));
const About = lazy(() => import('./pages/About'));
const Changelog = lazy(() => import('./pages/Changelog'));
const Compare = lazy(() => import('./pages/Compare'));
const Subscribe = lazy(() => import('./pages/Subscribe'));
const NotFound = lazy(() => import('./pages/NotFound'));

function ScrollToTop() {
  const { pathname, key } = useLocation();
  useEffect(() => {
    // Navigating back to a home view Home itself restores: skip the jump to
    // the top so the position restore happens within the same paint frame.
    if (pathname === '/' && key !== 'default') {
      try {
        if (sessionStorage.getItem(HOME_POS_KEY)) return;
      } catch { /* ignore */ }
    }
    window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
  }, [pathname, key]);
  return null;
}

/** hm.js only reports the initial page; SPA navigations need an explicit PV. */
function BaiduPageView() {
  const { pathname, search } = useLocation();
  const current = `${pathname}${search}`;
  const previous = useRef(current);

  useEffect(() => {
    if (previous.current === current) return;
    previous.current = current;
    const hmt = (window as Window & { _hmt?: { push: (...args: unknown[]) => void } })._hmt;
    hmt?.push(['_trackPageview', current]);
  }, [current]);

  return null;
}

export default function App() {
  return (
    <Layout>
      <ScrollToTop />
      <BaiduPageView />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route
          path="*"
          element={
            <Suspense fallback={<Loading />}>
              <Routes>
                <Route path="/plugins/:slug" element={<PluginDetail />} />
                <Route path="/subscribe" element={<Subscribe />} />
                <Route path="/about" element={<About />} />
                <Route path="/changelog" element={<Changelog />} />
                <Route path="/compare" element={<Compare />} />
                {/* Legacy URLs: the community and the public API docs were
                    retired; send stragglers (and crawlers) somewhere useful. */}
                <Route path="/community" element={<Navigate to="/" replace />} />
                <Route path="/community/*" element={<Navigate to="/" replace />} />
                <Route path="/api" element={<Navigate to="/about" replace />} />
                <Route path="/about/api" element={<Navigate to="/about" replace />} />
                <Route path="*" element={<NotFound />} />
              </Routes>
            </Suspense>
          }
        />
      </Routes>
    </Layout>
  );
}
