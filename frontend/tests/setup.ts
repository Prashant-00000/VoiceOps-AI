import '@testing-library/jest-dom/vitest';

// Minimal ResizeObserver polyfill for Recharts inside jsdom
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;
