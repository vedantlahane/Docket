import { type Metric, onCLS, onFCP, onINP, onLCP, onTTFB } from "web-vitals";

export interface DocketVitalSample {
  name: Metric["name"];
  value: number;
  rating: Metric["rating"];
}

declare global {
  interface Window {
    __DOCKET_VITALS__?: Partial<Record<Metric["name"], DocketVitalSample>>;
  }
}

export function initWebVitals(onReport?: (sample: DocketVitalSample) => void): void {
  const handle = (metric: Metric) => {
    const sample: DocketVitalSample = {
      name: metric.name,
      value: metric.value,
      rating: metric.rating,
    };
    if (typeof window !== "undefined") {
      window.__DOCKET_VITALS__ = {
        ...window.__DOCKET_VITALS__,
        [metric.name]: sample,
      };
    }
    onReport?.(sample);
  };

  onLCP(handle);
  onINP(handle);
  onCLS(handle);
  onFCP(handle);
  onTTFB(handle);
}
