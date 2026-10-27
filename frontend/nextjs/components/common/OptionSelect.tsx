'use client';

import React, { useEffect, useId, useRef, useState } from 'react';
import './option-select.css';

export interface OptionItem {
  value: string;
  label: string;
  description?: string;
}

interface OptionSelectProps {
  /** 读屏与 aria-label 用的字段名，例如「研究类型」 */
  label: string;
  value: string;
  options: OptionItem[];
  onChange: (value: string) => void;
  className?: string;
  /** 选项行是否带「 - 说明」后缀，保持与替换前的原生文案一致 */
  withDescription?: boolean;
}

/**
 * 受控列表框，替换原生 <select>：操作系统绘制的弹层（蓝底高亮、系统字号）不受页面样式控制，
 * 桌面与移动会各显示一套观感。取值仍由调用方传入的真实枚举决定。
 */
export default function OptionSelect({
  label,
  value,
  options,
  onChange,
  className = '',
  withDescription = false,
}: OptionSelectProps) {
  const [open, setOpen] = useState(false);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const optionRefs = useRef<Array<HTMLLIElement | null>>([]);
  const listId = useId();
  const selectedIndex = Math.max(0, options.findIndex((option) => option.value === value));
  const current = options[selectedIndex];

  const textOf = (option: OptionItem | undefined) =>
    option
      ? withDescription && option.description
        ? `${option.label} - ${option.description}`
        : option.label
      : '';

  useEffect(() => {
    if (!open) return;
    const closeOnOutside = (event: MouseEvent) => {
      if (!wrapperRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', closeOnOutside);
    const target = optionRefs.current[selectedIndex];
    target?.focus();
    target?.scrollIntoView({ block: 'nearest' });
    return () => document.removeEventListener('mousedown', closeOnOutside);
  }, [open, selectedIndex]);

  const focusOption = (index: number) => {
    const clamped = Math.min(Math.max(index, 0), options.length - 1);
    optionRefs.current[clamped]?.focus();
  };

  const relativeOfFocused = () => {
    const focused = document.activeElement;
    const index = optionRefs.current.findIndex((node) => node === focused);
    return index === -1 ? selectedIndex : index;
  };

  const choose = (next: string) => {
    setOpen(false);
    buttonRef.current?.focus();
    if (next !== value) onChange(next);
  };

  const handleListKeyDown = (event: React.KeyboardEvent) => {
    switch (event.key) {
      case 'ArrowDown':
        event.preventDefault();
        focusOption(relativeOfFocused() + 1);
        break;
      case 'ArrowUp':
        event.preventDefault();
        focusOption(relativeOfFocused() - 1);
        break;
      case 'Home':
        event.preventDefault();
        focusOption(0);
        break;
      case 'End':
        event.preventDefault();
        focusOption(options.length - 1);
        break;
      case 'Escape':
        event.preventDefault();
        setOpen(false);
        buttonRef.current?.focus();
        break;
      case 'Tab':
        setOpen(false);
        break;
      default:
        break;
    }
  };

  return (
    <div ref={wrapperRef} className={`wd-select ${className}`.trim()}>
      <button
        type="button"
        ref={buttonRef}
        className="wd-select-btn"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-label={`${label}：${textOf(current)}`}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="wd-select-value">{textOf(current)}</span>
        <span className="wd-select-caret" aria-hidden="true" />
      </button>
      {open && (
        <ul
          id={listId}
          role="listbox"
          aria-label={label}
          className="wd-select-list"
          onKeyDown={handleListKeyDown}
        >
          {options.map((option, index) => (
            <li
              key={option.value}
              ref={(node) => {
                optionRefs.current[index] = node;
              }}
              role="option"
              tabIndex={-1}
              aria-selected={option.value === value}
              className="wd-select-option"
              onClick={() => choose(option.value)}
            >
              {textOf(option)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
