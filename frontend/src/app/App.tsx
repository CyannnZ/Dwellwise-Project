import {lazy,Suspense} from 'react';
import LiveApp from './LiveApp';
import type {PreviewSeed} from '../features/chapters/types';
const PreviewApp=import.meta.env.DEV?lazy(()=>import('./PreviewApp')):null;
export default function App({preview,previewView}:{preview?:PreviewSeed;previewView?:string}){
  return PreviewApp&&(preview||previewView==='local')?<Suspense fallback={null}><PreviewApp preview={preview} previewView={previewView}/></Suspense>:<LiveApp/>;
}
