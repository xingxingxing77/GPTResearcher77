'use client';

import { useSyncExternalStore } from 'react';

/** 手机带判定，与 Tailwind `md`(768px) 对齐；全仓唯一断点来源。 */
export const MOBILE_MEDIA_QUERY = '(max-width: 767.98px)';

const subscribe = (onStoreChange: () => void) => {
  const query = window.matchMedia(MOBILE_MEDIA_QUERY);
  query.addEventListener('change', onStoreChange);
  return () => query.removeEventListener('change', onStoreChange);
};

const getSnapshot = () => window.matchMedia(MOBILE_MEDIA_QUERY).matches;

// 服务端与水合首帧统一按桌面渲染，水合提交后立即由 React 同步校正，
// 因此不需要在条件分支里各自 useState + resize 监听。
const getServerSnapshot = () => false;

export const useIsMobile = (): boolean =>
  useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
