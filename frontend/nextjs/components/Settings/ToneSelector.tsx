import React from 'react';
import { TONE_OPTIONS } from '@/config/researchOptions';
import OptionSelect from '@/components/common/OptionSelect';

interface ToneSelectorProps {
  tone: string;
  onToneChange: (value: string) => void;
}

export default function ToneSelector({ tone, onToneChange }: ToneSelectorProps) {
  return (
    <div className="form-group">
      <span className="agent_question">Tone </span>
      <OptionSelect
        label="Tone"
        value={tone}
        options={TONE_OPTIONS}
        onChange={onToneChange}
        className="wd-select--block"
      />
    </div>
  );
}
