import React from 'react';
import OptionSelect from '@/components/common/OptionSelect';
import { useIsMobile } from '@/hooks/useIsMobile';

const LAYOUT_OPTIONS = [
  { value: 'research', label: 'Research - Traditional research layout with detailed results' },
  { value: 'copilot', label: 'Copilot - Side-by-side research and chat interface' },
];

interface LayoutSelectorProps {
  layoutType: string;
  onLayoutChange: (value: string) => void;
}

export default function LayoutSelector({ layoutType, onLayoutChange }: LayoutSelectorProps) {
  // layoutType 只被桌面报告页消费（DesktopReport 的 copilot 并排/堆叠切换）；
  // 移动报告页有自己的常驻追问栏，不读这个值，在手机带隐藏以免出现无效开关。
  const isMobile = useIsMobile();

  if (isMobile) {
    return null;
  }

  return (
    <div className="form-group">
      <span className="agent_question">Layout Type </span>
      <OptionSelect
        label="Layout Type"
        value={layoutType}
        options={LAYOUT_OPTIONS}
        onChange={onLayoutChange}
        className="wd-select--block"
      />
    </div>
  );
}
