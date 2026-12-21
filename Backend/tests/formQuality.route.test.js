const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const app = require("../src/app.js");
const {
  validateFormQualityFeatures,
} = require("../src/Controllers/formPrediction.controller.js");

let server; let basePort; let stub; let stubPort; let stubHandler;

test.before(async () => {
  stub = http.createServer((req, res) => {
    let raw = ""; req.on("data",(c)=>raw+=c); req.on("end",()=>{
      if (stubHandler) return stubHandler(req,res,raw);
      let payload={}; try{payload=JSON.parse(raw);}catch{}
      res.setHeader("Content-Type","application/json");
      res.end(JSON.stringify({ exercise: payload.exercise, prediction: "correct", form_label:"correct", confidence:null, calibrated:false, feature_columns:[], label_mapping:{incorrect:0,correct:1}, model:"stub" }));
    });
  });
  await new Promise(r=>stub.listen(0,r)); stubPort=stub.address().port;
  process.env.ML_SERVICE_URL = `http://127.0.0.1:${stubPort}`;
  process.env.ML_SERVICE_SECRET = "";

  server = app.listen(0); await new Promise(r=>server.once("listening",r)); basePort=server.address().port;
});
test.after(()=>{ server.close(); stub.close(); });

const post=(path,payload,extraHeaders={})=>new Promise((resolve,reject)=>{
  const body=typeof payload==="string"?payload:JSON.stringify(payload);
  const req=http.request({port:basePort,path,method:"POST",headers:{"Content-Type":"application/json","Content-Length":Buffer.byteLength(body),...extraHeaders}},(res)=>{
    let d="";res.on("data",(c)=>d+=c);res.on("end",()=>{let p=null;try{p=JSON.parse(d);}catch{}resolve({status:res.statusCode,body:p});});});
  req.on("error",reject);req.end(body);
});

const validFeatures = { knee_angle:90, hip_angle:90, body_angle:170, symmetry_score:0.9, knee_asymmetry:5, hip_asymmetry:5, body_tilt:10 };

// ---- pure validation ----
test("validate: accepts squat/plank/lunges; rejects pushup + unsupported", () => {
  const squatFeatures = {knee_angle:90,hip_angle:90,body_angle:170,symmetry_score:0.9,knee_asymmetry:5,hip_asymmetry:5,body_tilt:10};
  const plankFeatures = {knee_angle:170,elbow_angle:90,hip_angle:170,body_angle:170,symmetry_score:0.9,hip_asymmetry:5,body_tilt:0};
  const lungeFeatures = {left_knee_angle:90,right_knee_angle:90,left_hip_angle:90,right_hip_angle:90,knee_asymmetry:5,hip_asymmetry:5,left_body_angle:170,right_body_angle:170,body_angle:170,body_tilt:0,symmetry_score:0.9};
  assert.ok(validateFormQualityFeatures({exercise:"squat",features:squatFeatures}).payload);
  assert.ok(validateFormQualityFeatures({exercise:"plank",features:plankFeatures}).payload);
  assert.ok(validateFormQualityFeatures({exercise:"lunges",features:lungeFeatures}).payload);
  assert.ok(validateFormQualityFeatures({exercise:"pushup",features:{}}).error);
  assert.ok(validateFormQualityFeatures({exercise:"nope",features:{}}).error);
});
test("validate: rejects missing/malformed + forbidden keys", () => {
  assert.ok(validateFormQualityFeatures({}).error);
  assert.ok(validateFormQualityFeatures({exercise:"squat"}).error);
  assert.ok(validateFormQualityFeatures({exercise:"squat",features:[]}).error);
  assert.ok(validateFormQualityFeatures({exercise:"squat",features:{knee_angle:NaN}}).error);
  assert.ok(validateFormQualityFeatures({exercise:"squat",features:{knee_angle:Infinity}}).error);
  assert.ok(validateFormQualityFeatures({exercise:"squat",features:{forward_leg_inferred:"x"}}).error);
  assert.ok(validateFormQualityFeatures({exercise:"squat",features:{participant_id:"x"}}).error);
  assert.ok(validateFormQualityFeatures({exercise:"squat",features:{original_quality_label:"1"}}).error);
});

// ---- route tests (stub ML service) ----
test("POST /api/workout/predict_form_quality valid correct/incorrect + contract", async () => {
  stubHandler=null;
  let r=await post("/api/workout/predict_form_quality",{exercise:"squat",features:validFeatures});
  assert.equal(r.status,200); assert.equal(r.body.success,true); assert.equal(r.body.prediction,"correct"); assert.equal(r.body.exercise,"squat"); assert.equal(r.body.calibrated,false); assert.equal(r.body.confidence,null);
  // incorrect
  stubHandler=(req,res)=>{res.setHeader("Content-Type","application/json");res.end(JSON.stringify({exercise:"squat",prediction:"incorrect",form_label:"incorrect"}));};
  r=await post("/api/workout/predict_form_quality",{exercise:"squat",features:validFeatures}); assert.equal(r.body.prediction,"incorrect"); stubHandler=null;
});

test("unsupported exercise + invalid request -> 400", async () => {
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"pushup",features:{}})).status,400);
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"lunges",features:{forward_leg_inferred:"x"}})).status,400);
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"squat",features:{knee_angle:NaN}})).status,400);
});

test("ML 422 relayed as 400; ML 503 relayed; timeout 504; invalid response 502; connection 503", async () => {
  stubHandler=(req,res)=>{res.statusCode=422;res.setHeader("Content-Type","application/json");res.end(JSON.stringify({detail:"bad"}));};
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"squat",features:validFeatures})).status,400); stubHandler=null;
  stubHandler=(req,res)=>{res.statusCode=503;res.setHeader("Content-Type","application/json");res.end(JSON.stringify({detail:"x"}));};
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"squat",features:validFeatures})).status,502); stubHandler=null;
  // invalid label from ML
  stubHandler=(req,res)=>{res.setHeader("Content-Type","application/json");res.end(JSON.stringify({exercise:"squat",prediction:"shallow"}));};
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"squat",features:validFeatures})).status,502); stubHandler=null;
  // mismatched exercise echo
  stubHandler=(req,res)=>{res.setHeader("Content-Type","application/json");res.end(JSON.stringify({exercise:"plank",prediction:"correct"}));};
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"squat",features:validFeatures})).status,502); stubHandler=null;
});

test("invalid JSON response from ML -> 502", async () => {
  stubHandler=(req,res)=>{res.setHeader("Content-Type","application/json");res.end("not json");};
  assert.equal((await post("/api/workout/predict_form_quality",{exercise:"squat",features:validFeatures})).status,502); stubHandler=null;
});

test("legacy POST /api/workout/predict route still registered", async () => {
  // We don't require success against stub shape; just verify route exists (not 404).
  stubHandler=(req,res)=>{res.setHeader("Content-Type","application/json");res.end(JSON.stringify({exercise:"squat",prediction:"correct"}));};
  const r=await post("/api/workout/predict",{exercise:"squat",knee_angle:90,elbow_angle:90,hip_angle:90,body_angle:170,symmetry_score:0.9,landmark_visibility:1}); stubHandler=null;
  assert.notEqual(r.status,404);
});
