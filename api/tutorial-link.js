import crypto from 'node:crypto';
import { issueSignedToken, presignUrl } from '@vercel/blob';
export default async function handler(request) {
  const headers = {'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer'};
  const deny = () => new Response(null,{status:403,headers});
  if (!['GET','HEAD'].includes(request.method) || process.env.DB_VIDEO_BLOB !== '1' || !process.env.SECRET_KEY) return deny();
  const [body, sig] = (new URL(request.url).searchParams.get('token') || '').split('.');
  if (!body || !/^[a-f0-9]{64}$/.test(sig || '')) return deny();
  const expected = crypto.createHmac('sha256',process.env.SECRET_KEY.trim()).update('tutorial.'+body).digest();
  if (!crypto.timingSafeEqual(expected,Buffer.from(sig,'hex'))) return deny();
  const {slug,exp} = JSON.parse(Buffer.from(body,'base64url').toString());
  if (!Number.isInteger(exp) || exp <= Date.now()/1000 || !/^[a-z0-9-]+$/.test(slug)) return deny();
  const pathname = 'tutoriais/'+slug+'.mp4';
  const operation = request.method.toLowerCase();
  const token = await issueSignedToken({pathname,operations:[operation],validUntil:Date.now()+300000});
  const {presignedUrl} = await presignUrl(token,{pathname,operation,access:'private'});
  return new Response(null,{status:307,headers:{...headers,Location:presignedUrl}});
}
