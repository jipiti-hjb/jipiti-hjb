import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

window.GOV_DS_CONFIG = { iconsPath: '/assets/icons' };

// Local, zero-egress fonts: IBM Plex Sans for the UI, Roboto Slab for grade numerals.
import '@gov-design-system-ce/fonts/lib/roboto.css';
import '@fontsource/ibm-plex-sans/400.css';
import '@fontsource/ibm-plex-sans/500.css';
import '@fontsource/ibm-plex-sans/600.css';
import '@fontsource/ibm-plex-sans/700.css';
import '@fontsource/roboto-slab/500.css';
import '@fontsource/roboto-slab/700.css';

// gov.cz design system, root bundles. tokens.css must stay first.
import '@gov-design-system-ce/styles/tokens.css';
import '@gov-design-system-ce/styles/styles.css';
import '@gov-design-system-ce/styles/layout.css';
import '@gov-design-system-ce/styles/components.css';
import '@gov-design-system-ce/styles/animations.css';

import './styles/tokens.css';
import './styles/app.css';

import { defineCustomElements } from '@gov-design-system-ce/components/loader';
import { App } from './App';

defineCustomElements(window);

const rootEl = document.getElementById('root');
if (!rootEl) {
  throw new Error('Root element #root nebyl nalezen.');
}

createRoot(rootEl).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
