import React from 'react';
import OptionSelect from '@/components/common/OptionSelect';
import { useIsMobile } from '@/hooks/useIsMobile';

const LAYOUT_OPTIONS = [
  { value: 'research', label: '研究——传统研究布局，展示详细结果' },
  { value: 'copilot', label: '副驾驶——研究与追问并排界面' },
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
      <span className="agent_question">布局类型 </span>
      <OptionSelect
        label="布局类型"
        value={layoutType}
        options={LAYOUT_OPTIONS}
        onChange={onLayoutChange}
        className="wd-select--block"
      />
    </div>
  );
}
