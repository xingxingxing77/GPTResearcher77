// 人工反馈面板：章节按钮点选后把「章节名：」插进输入框，配合后端只重规划被点名的章节

import React, { useState } from 'react';

interface HumanFeedbackProps {
  questionForHuman: string | false;
  onFeedbackSubmit: (feedback: string | null) => void;
}

const HumanFeedback: React.FC<HumanFeedbackProps> = ({ questionForHuman, onFeedbackSubmit }) => {
  const [userFeedback, setUserFeedback] = useState<string>('');

  // 后端把章节逐行写成 "- 标题"，其余行作为说明文字
  const lines = (questionForHuman || '').split('\n');
  const sections = lines
    .filter((line) => line.trim().startsWith('- '))
    .map((line) => line.trim().slice(2));
  const intro = lines
    .filter((line) => !line.trim().startsWith('- '))
    .join('\n')
    .trim();

  const insertSection = (section: string) => {
    const prefix = `${section}：`;
    if (userFeedback.includes(prefix)) return;
    setUserFeedback(userFeedback ? `${userFeedback}\n${prefix}` : prefix);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onFeedbackSubmit(userFeedback === '' ? null : userFeedback);
    setUserFeedback('');
  };

  return (
    <div className="bg-gray-100 p-4 rounded-lg shadow-md">
      <h3 className="text-lg font-semibold mb-2">需要人工反馈</h3>
      <p className="mb-2 whitespace-pre-wrap">{intro}</p>
      {sections.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-3">
          {sections.map((section) => (
            <button
              key={section}
              type="button"
              onClick={() => insertSection(section)}
              className="px-3 py-1 text-sm bg-white border rounded-full hover:bg-blue-50"
              title="点击插入该章节，只反馈这一章"
            >
              {section}
            </button>
          ))}
        </div>
      )}
      <form onSubmit={handleSubmit}>
        <textarea
          className="w-full p-2 border rounded-md"
          value={userFeedback}
          onChange={(e) => setUserFeedback(e.target.value)}
          placeholder="在这里输入你的反馈（留空表示无反馈）"
        />
        <button
          type="submit"
          className="mt-2 px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600"
        >
          Submit Feedback
        </button>
      </form>
    </div>
  );
};

export default HumanFeedback;
