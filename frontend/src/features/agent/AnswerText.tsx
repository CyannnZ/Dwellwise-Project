import {Fragment,type ReactNode} from 'react';

function bold(text:string,prefix:string):ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part,index)=>part.startsWith('**')&&part.endsWith('**')?<strong key={prefix+index}>{part.slice(2,-2)}</strong>:<Fragment key={prefix+index}>{part}</Fragment>);
}
// A Google Maps place search, matching the host's allowance; it states no fact.
const MAP_SEARCH=/^https:\/\/www\.google\.com\/maps\/search\/\?api=1&query=[^&#\s()]{1,200}$/;
// Links render only when their URL is in the evidence allowlist (or is a map search); others show as plain text.
function inlineText(text:string,allowed:ReadonlySet<string>=new Set()):ReactNode {
  const parts=text.split(/(\[[^\]\n]+\]\(https?:\/\/[^)\s]+\))/g);
  return parts.map((part,index)=>{
    const match=/^\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)$/.exec(part);
    if(!match)return <Fragment key={index}>{bold(part,`${index}-`)}</Fragment>;
    return allowed.has(match[2])||MAP_SEARCH.test(match[2])?<a key={index} href={match[2]} target="_blank" rel="noreferrer">{match[1]}</a>:<Fragment key={index}>{match[1]}</Fragment>;
  });
}
function cells(line:string){return line.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(cell=>cell.trim());}

// A small, escaped display subset. No HTML execution; a link is clickable only
// when its URL belongs to the registered evidence shown with this answer.
export default function AnswerText({text,allowedUrls}:{text:string;allowedUrls?:ReadonlySet<string>}){
  const inline=(value:string)=>inlineText(value,allowedUrls);
  const lines=text.split('\n');const blocks:ReactNode[]=[];
  for(let i=0;i<lines.length;){
    if(!lines[i].trim()){i++;continue;}
    if(i+1<lines.length&&lines[i].includes('|')&&/^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i+1])&&lines[i+1].includes('-')){
      const headers=cells(lines[i]);const rows:string[][]=[];i+=2;
      while(i<lines.length&&lines[i].includes('|')&&lines[i].trim()){rows.push(cells(lines[i]));i++;}
      blocks.push(<div className="agent-answer-table" key={blocks.length}><table><caption>Comparison from the advisor's reply</caption><thead><tr>{headers.map((cell,index)=><th key={index}>{inline(cell)}</th>)}</tr></thead><tbody>{rows.map((row,index)=><tr key={index}>{headers.map((_,column)=><td key={column}>{inline(row[column]??'')}</td>)}</tr>)}</tbody></table></div>);
    }else{
      const paragraph:string[]=[lines[i++]];
      while(i<lines.length&&lines[i].trim()&&!(i+1<lines.length&&lines[i].includes('|')&&/^[\s:|-]+$/.test(lines[i+1])))paragraph.push(lines[i++]);
      blocks.push(<p key={blocks.length}>{inline(paragraph.join('\n'))}</p>);
    }
  }
  return <div className="agent-answer">{blocks}</div>;
}
