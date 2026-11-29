import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

// Configure local gov.cz icons path before mounting so zero icon 404s occur
window.GOV_DS_CONFIG = { iconsPath: '/assets/icons' };

// Local zero-egress bundled fonts (Roboto via gov.cz + Roboto Slab for Roman numerals)
import '@gov-design-system-ce/fonts/lib/roboto.css';
import '@fontsource/roboto-slab/500.css';
import '@fontsource/roboto-slab/600.css';
import '@fontsource/roboto-slab/700.css';

// Official Czech DIA gov.cz root stylesheets (v4.7+)
import '@gov-design-system-ce/styles/tokens.css';
import '@gov-design-system-ce/styles/styles.css';
import '@gov-design-system-ce/styles/layout.css';
import '@gov-design-system-ce/styles/components.css';
import '@gov-design-system-ce/styles/animations.css';

// FN Brno #1B2D60 token overrides + clinical dashboard styles
import './styles/tokens.css';
import './styles/app.css';

import { App } from './App';

const rootEl = document.getElementById('root');
if (!rootEl) {
  throw new Error('Root element #root nebyl nalezen.');
}

createRoot(rootEl).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
