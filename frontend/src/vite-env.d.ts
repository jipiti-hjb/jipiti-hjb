/// <reference types="vite/client" />

interface GovDsConfig {
  iconsPath?: string;
}

declare global {
  interface Window {
    GOV_DS_CONFIG?: GovDsConfig;
  }
}

export {};
