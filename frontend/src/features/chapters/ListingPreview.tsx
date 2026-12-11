import type {PreviewListing} from '../../api/stream';
import './listing-preview.css';

function safeLink(row:PreviewListing){
  try {
    const page=new URL(row.url);
    return page.protocol==='https:' && !page.username && !page.password &&
      page.hostname.replace(/^www\./,'')===row.domain.replace(/^www\./,'');
  } catch { return false; }
}

export function ListingPreview({rows,english}:{rows:PreviewListing[];english:boolean}){
  const listings=rows.filter(safeLink);
  if(!listings.length)return null;
  const t=(en:string,zh:string)=>english?en:zh;
  return <section className="listing-preview">
    <strong role="status">{t(`Found so far · ${listings.length}`,`已找到 ${listings.length} 套房源`)}</strong>
    <p>{t('You can open these listings now. I’m still checking the results, so the final list may change.',
      '可以先打开原网页查看。搜索和核对还在进行，最终清单可能调整。')}</p>
    <ul>{listings.map((row,i)=>{
      const layout=row.bedrooms===null?'':row.bedrooms===0?t('Studio','开间'):t(`${row.bedrooms} BR`,`${row.bedrooms} 卧`);
      const rent=row.listed_rent===null?t('Base rent unknown','基础月租未知'):
        '$'+row.listed_rent.toLocaleString('en-US')+t('/mo base',' / 月基础租金');
      const date=new Date(row.observed_at);
      return <li key={row.url+i}>
        <a href={row.url} target="_blank" rel="noopener noreferrer">{row.title} <span aria-hidden="true">↗</span></a>
        <b>{[layout,rent].filter(Boolean).join(' · ')}</b>
        <small>{row.domain}{Number.isFinite(date.getTime())&&<> · {t('Checked ','查看于 ')}
          <time dateTime={row.observed_at}>{date.toLocaleString(english?'en-US':'zh-CN',{dateStyle:'short',timeStyle:'short'})}</time></>}</small>
      </li>;
    })}</ul>
  </section>;
}
