import { Fragment } from 'react';
import { MarkdownMessage } from './MarkdownMessage';

interface Props {
  content: string;
  shouldHighlightBlock: (text: string) => boolean;
}

function ClauseTable({ markup, highlight }: { markup: string; highlight: Props['shouldHighlightBlock'] }) {
  // 在脱离页面的模板中读取表格，只用 React 输出纯文本和合并行列数。
  const template = document.createElement('template');
  template.innerHTML = markup.replace(/<br\s*\/?>/gi, '\n');
  const table = template.content.querySelector('table');
  if (!table?.rows.length) return <p>{template.content.textContent}</p>;

  return (
    <div className="markdown-table-wrap clause-table">
      <table aria-label="条款原文表格">
        <tbody>
          {Array.from(table.rows, (row, i) => (
            <tr key={i}>
              {Array.from(row.cells, (cell, j) => {
                const Tag = cell.tagName === 'TH' ? 'th' : 'td';
                const text = cell.textContent?.trim() ?? '';
                return (
                  <Tag key={j} rowSpan={cell.rowSpan} colSpan={cell.colSpan}>
                    <span className={text && highlight(text) ? 'is-highlighted' : undefined}>{text}</span>
                  </Tag>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ClauseContent({ content, shouldHighlightBlock }: Props) {
  // 仅解析引用中的表格，普通对话和代码示例仍沿用 Markdown 渲染。
  const parts = content.split(/(<table\b[^>]*>[\s\S]*?<\/table\s*>)/gi);
  return (
    <div className="markdown-message clause-document">
      {parts.map((part, index) => (
        <Fragment key={index}>
          {index % 2 === 1 ? (
            <ClauseTable markup={part} highlight={shouldHighlightBlock} />
          ) : part.trim() ? (
            <MarkdownMessage content={part} shouldHighlightBlock={shouldHighlightBlock} />
          ) : null}
        </Fragment>
      ))}
    </div>
  );
}
