export interface DocketRuntimeConfig {
  API_URL?: string;
  MOCK_MODE?: string;
  SHOW_MOCK_MARKERS?: string;
  DEMO_MODE?: string;
}

declare global {
  interface Window {
    __DOCKET_CONFIG__?: DocketRuntimeConfig;
  }
}
