import {api} from '../api/client';

export function adminApi<T>(path:string,body?:unknown,method?:string) {
  return api<T>('/admin'+path,body,method);
}

export function debugApi<T>(path:string,body?:unknown,method?:string) {
  return adminApi<T>('/debug'+path,body,method);
}
