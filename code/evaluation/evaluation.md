# Evaluation Report — Campaign Agent Audit

- Generated: 2026-12-13T01:50:05.777369+00:00
- Requests file: `/home/vishal/D DRIVE/hackerrank/dataset/marketing_requests.csv` (500 cases)
- Agent output CSV: `/home/vishal/D DRIVE/hackerrank/output.csv`
- Traces dir: `/home/vishal/D DRIVE/hackerrank/code/traces`
- Evaluator: deterministic checks + LLM-as-judge (judge-rubric-v3, mode=all, backend=codex-cli, model=codex-config-default)
- Judge independence note: judge and planner may share a model family; treat qualitative scores as a consistency audit, not an independent human review.

## Aggregate pass rates

| Dimension | pass | warn | fail | pass rate |
| --- | --- | --- | --- | --- |
| 1. Evidence retrieval | 500 | 0 | 0 | 100.0% |
| 2. Reasoning & claim grounding | 200 | 217 | 83 | 40.0% |
| 3. Decision & constraints | 485 | 15 | 0 | 97.0% |
| Overall case verdict | 194 | 223 | 83 | 38.8% |

LLM-judge means over 500 judged cases: rationale 4.12/5 · creative 4.09/5 · comparisons 3.81/5 · evidence 4.26/5

## Failure taxonomy (warn+fail checks)

| Code | Count | Cases |
| --- | --- | --- |
| `R_JUDGE_WARN` | 202 | case_36, case_37, case_41, case_43, case_44, case_46, case_47, case_48 (+194 more) |
| `R_JUDGE_FAIL` | 83 | case_50, case_52, case_57, case_59, case_61, case_68, case_72, case_73 (+75 more) |
| `R_RATIONALE_NUMBERS` | 39 | case_57, case_61, case_67, case_93, case_103, case_107, case_109, case_126 (+31 more) |
| `R_CREATIVE_NOT_INSPECTED` | 10 | case_55, case_109, case_119, case_124, case_168, case_172, case_281, case_406 (+2 more) |
| `D_UNALLOCATED_ABOVE_GREEDY` | 8 | case_54, case_63, case_197, case_247, case_307, case_308, case_332, case_333 |
| `D_GREEDY_DEVIATION` | 7 | case_64, case_157, case_171, case_267, case_293, case_304, case_326 |

## Per-case verdicts

| Case | Evidence | Reasoning | Decision | Overall | Retries | Judge (rat/crea/comp/evid) |
| --- | --- | --- | --- | --- | --- | --- |
| case_36 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_37 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_38 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_41 | pass | warn | pass | warn | 0 | 3/–/3/5 |
| case_43 | pass | warn | pass | warn | 0 | 5/–/–/3 |
| case_44 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_46 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_47 | pass | warn | pass | warn | 0 | 4/–/3/4 |
| case_48 | pass | warn | pass | warn | 0 | 5/–/5/4 |
| case_49 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_50 | pass | fail | pass | fail | 1 | 3/4/2/4 |
| case_52 | pass | fail | pass | fail | 0 | 3/3/2/4 |
| case_54 | pass | pass | warn | warn | 0 | 5/–/–/5 |
| case_55 | pass | warn | pass | warn | 0 | 5/4/3/5 |
| case_57 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_58 | pass | warn | pass | warn | 0 | 4/–/3/4 |
| case_59 | pass | fail | pass | fail | 0 | 1/–/–/3 |
| case_60 | pass | pass | pass | pass | 0 | 5/5/–/5 |
| case_61 | pass | fail | pass | fail | 0 | 2/3/2/4 |
| case_62 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_63 | pass | pass | warn | warn | 0 | 5/–/–/5 |
| case_64 | pass | warn | warn | warn | 0 | 4/–/–/3 |
| case_65 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_67 | pass | warn | pass | warn | 0 | 5/–/–/5 |
| case_68 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_70 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_71 | pass | warn | pass | warn | 0 | 4/4/3/4 |
| case_72 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_73 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_74 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_75 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_76 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_77 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_78 | pass | warn | pass | warn | 0 | 4/3/4/4 |
| case_80 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_81 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_82 | pass | warn | pass | warn | 0 | 4/4/4/5 |
| case_83 | pass | pass | pass | pass | 0 | 5/5/–/5 |
| case_85 | pass | warn | pass | warn | 0 | 3/–/4/4 |
| case_86 | pass | warn | pass | warn | 0 | 5/4/3/4 |
| case_87 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_88 | pass | warn | pass | warn | 0 | 5/3/4/4 |
| case_89 | pass | warn | pass | warn | 0 | 5/–/3/5 |
| case_90 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_91 | pass | fail | pass | fail | 0 | 2/3/2/3 |
| case_93 | pass | warn | pass | warn | 0 | 4/4/4/4 |
| case_94 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_99 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_100 | pass | warn | pass | warn | 0 | 5/5/3/5 |
| case_101 | pass | warn | pass | warn | 0 | 5/4/–/5 |
| case_102 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_103 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_106 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_107 | pass | warn | pass | warn | 0 | 4/4/4/4 |
| case_109 | pass | fail | pass | fail | 0 | 5/3/2/4 |
| case_111 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_112 | pass | warn | pass | warn | 0 | 5/–/5/4 |
| case_113 | pass | warn | pass | warn | 1 | 4/3/3/4 |
| case_114 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_115 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_116 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_117 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_118 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_119 | pass | warn | pass | warn | 0 | 4/3/3/4 |
| case_121 | pass | warn | pass | warn | 0 | 5/4/5/4 |
| case_122 | pass | fail | pass | fail | 0 | 5/4/2/4 |
| case_123 | pass | warn | pass | warn | 0 | 4/–/3/4 |
| case_124 | pass | fail | pass | fail | 0 | 5/2/4/4 |
| case_126 | pass | warn | pass | warn | 0 | 5/4/5/4 |
| case_127 | pass | warn | pass | warn | 0 | 5/5/5/5 |
| case_128 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_129 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_131 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_132 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_133 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_134 | pass | warn | pass | warn | 0 | 4/–/4/4 |
| case_135 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_138 | pass | fail | pass | fail | 1 | 2/4/2/4 |
| case_139 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_140 | pass | fail | pass | fail | 0 | 1/–/–/2 |
| case_141 | pass | pass | pass | pass | 0 | 5/5/–/4 |
| case_142 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_143 | pass | warn | pass | warn | 0 | 5/4/3/5 |
| case_145 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_147 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_148 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_149 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_150 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_151 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_152 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_153 | pass | fail | pass | fail | 0 | 1/3/1/3 |
| case_155 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_156 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_157 | pass | warn | warn | warn | 0 | 4/–/–/4 |
| case_158 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_160 | pass | fail | pass | fail | 0 | 2/2/–/2 |
| case_161 | pass | warn | pass | warn | 0 | 5/3/4/3 |
| case_162 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_164 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_165 | pass | warn | pass | warn | 0 | 5/4/4/5 |
| case_166 | pass | warn | pass | warn | 0 | 3/–/3/4 |
| case_168 | pass | warn | pass | warn | 0 | 4/3/3/4 |
| case_169 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_170 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_171 | pass | warn | warn | warn | 0 | 3/3/–/3 |
| case_172 | pass | warn | pass | warn | 0 | 5/4/3/3 |
| case_173 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_175 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_176 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_177 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_178 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_179 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_180 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_182 | pass | fail | pass | fail | 0 | 3/3/2/4 |
| case_183 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_184 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_188 | pass | fail | pass | fail | 0 | 3/–/–/2 |
| case_189 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_190 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_191 | pass | warn | pass | warn | 0 | 5/–/–/3 |
| case_192 | pass | warn | pass | warn | 0 | 4/4/3/4 |
| case_193 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_195 | pass | warn | pass | warn | 0 | 5/4/3/4 |
| case_196 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_197 | pass | pass | warn | warn | 0 | 5/–/–/5 |
| case_198 | pass | warn | pass | warn | 0 | 4/–/–/3 |
| case_199 | pass | warn | pass | warn | 0 | 5/–/–/5 |
| case_200 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_201 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_202 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_205 | pass | warn | pass | warn | 0 | 5/3/3/4 |
| case_207 | pass | warn | pass | warn | 0 | 5/3/3/4 |
| case_208 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_209 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_210 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_211 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_212 | pass | warn | pass | warn | 0 | 4/4/–/3 |
| case_213 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_214 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_215 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_216 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_217 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_218 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_219 | pass | fail | pass | fail | 1 | 2/3/1/4 |
| case_221 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_222 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_224 | pass | warn | pass | warn | 0 | 5/5/3/5 |
| case_225 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_226 | pass | warn | pass | warn | 0 | 5/–/–/5 |
| case_227 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_228 | pass | warn | pass | warn | 0 | 5/4/4/5 |
| case_229 | pass | fail | pass | fail | 0 | 2/2/2/2 |
| case_231 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_232 | pass | warn | pass | warn | 0 | 5/4/–/4 |
| case_233 | pass | warn | pass | warn | 0 | 5/4/3/5 |
| case_234 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_235 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_236 | pass | warn | pass | warn | 0 | 5/5/3/4 |
| case_237 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_238 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_240 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_241 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_242 | pass | warn | pass | warn | 0 | 4/4/3/4 |
| case_243 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_244 | pass | warn | pass | warn | 0 | 4/–/3/4 |
| case_245 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_246 | pass | pass | pass | pass | 0 | 5/5/5/4 |
| case_247 | pass | pass | warn | warn | 0 | 5/–/–/5 |
| case_249 | pass | fail | pass | fail | 0 | 2/3/4/4 |
| case_250 | pass | warn | pass | warn | 0 | 3/–/3/3 |
| case_251 | pass | fail | pass | fail | 0 | 2/–/3/4 |
| case_253 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_254 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_255 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_256 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_257 | pass | warn | pass | warn | 0 | 5/4/4/4 |
| case_258 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_260 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_261 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_263 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_264 | pass | warn | pass | warn | 0 | 4/4/3/4 |
| case_265 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_266 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_267 | pass | warn | warn | warn | 0 | 4/–/–/4 |
| case_268 | pass | warn | pass | warn | 0 | 4/3/3/3 |
| case_270 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_272 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_273 | pass | warn | pass | warn | 0 | 3/–/3/3 |
| case_274 | pass | pass | pass | pass | 0 | 4/–/–/4 |
| case_275 | pass | warn | pass | warn | 0 | 5/4/–/4 |
| case_276 | pass | warn | pass | warn | 0 | 3/3/–/4 |
| case_277 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_281 | pass | warn | pass | warn | 0 | 4/4/3/4 |
| case_282 | pass | fail | pass | fail | 0 | 2/–/2/4 |
| case_283 | pass | fail | pass | fail | 0 | 3/–/–/2 |
| case_285 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_287 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_288 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_289 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_290 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_291 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_293 | pass | fail | warn | fail | 0 | 2/–/3/4 |
| case_294 | pass | warn | pass | warn | 0 | 3/–/3/4 |
| case_295 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_296 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_297 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_298 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_299 | pass | warn | pass | warn | 0 | 5/–/–/5 |
| case_300 | pass | fail | pass | fail | 0 | 3/–/–/2 |
| case_302 | pass | warn | pass | warn | 0 | 3/4/5/4 |
| case_303 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_304 | pass | fail | warn | fail | 0 | 5/4/2/4 |
| case_305 | pass | warn | pass | warn | 0 | 5/4/5/4 |
| case_306 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_307 | pass | pass | warn | warn | 0 | 5/–/–/5 |
| case_308 | pass | pass | warn | warn | 0 | 5/–/–/5 |
| case_309 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_311 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_312 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_313 | pass | pass | pass | pass | 0 | 5/4/4/5 |
| case_314 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_315 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_316 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_317 | pass | warn | pass | warn | 0 | 5/–/5/5 |
| case_318 | pass | warn | pass | warn | 0 | 5/–/3/5 |
| case_319 | pass | pass | pass | pass | 0 | 5/5/5/4 |
| case_320 | pass | warn | pass | warn | 0 | 5/5/4/5 |
| case_322 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_323 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_325 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_326 | pass | warn | warn | warn | 0 | 5/–/–/4 |
| case_327 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_328 | pass | warn | pass | warn | 0 | 5/5/4/5 |
| case_329 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_330 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_331 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_332 | pass | warn | warn | warn | 0 | 3/4/4/4 |
| case_333 | pass | warn | warn | warn | 0 | 5/4/4/5 |
| case_334 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_335 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_336 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_337 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_339 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_340 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_342 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_343 | pass | fail | pass | fail | 0 | 1/–/–/3 |
| case_346 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_347 | pass | warn | pass | warn | 0 | 3/–/3/4 |
| case_348 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_349 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_350 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_351 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_352 | pass | warn | pass | warn | 0 | 4/4/3/4 |
| case_353 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_354 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_355 | pass | warn | pass | warn | 0 | 4/–/4/4 |
| case_358 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_359 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_360 | pass | pass | pass | pass | 0 | 5/5/–/5 |
| case_361 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_362 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_364 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_365 | pass | pass | pass | pass | 0 | 4/–/–/4 |
| case_366 | pass | warn | pass | warn | 0 | 3/3/–/4 |
| case_367 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_370 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_371 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_372 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_374 | pass | warn | pass | warn | 0 | 5/5/3/5 |
| case_375 | pass | fail | pass | fail | 0 | 2/5/2/5 |
| case_376 | pass | warn | pass | warn | 1 | 4/4/4/5 |
| case_377 | pass | fail | pass | fail | 0 | 3/–/–/2 |
| case_378 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_379 | pass | fail | pass | fail | 0 | 2/5/4/4 |
| case_380 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_382 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_383 | pass | warn | pass | warn | 0 | 5/5/4/5 |
| case_384 | pass | warn | pass | warn | 0 | 4/4/3/4 |
| case_385 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_386 | pass | warn | pass | warn | 0 | 4/4/4/4 |
| case_387 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_388 | pass | warn | pass | warn | 0 | 5/4/5/5 |
| case_389 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_390 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_391 | pass | pass | pass | pass | 1 | 5/5/5/5 |
| case_392 | pass | fail | pass | fail | 0 | 2/4/3/4 |
| case_393 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_394 | pass | pass | pass | pass | 0 | 5/4/4/5 |
| case_395 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_396 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_397 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_398 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_399 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_400 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_401 | pass | warn | pass | warn | 0 | 5/5/4/5 |
| case_402 | pass | warn | pass | warn | 0 | 3/–/3/4 |
| case_404 | pass | warn | pass | warn | 0 | 5/4/5/5 |
| case_406 | pass | warn | pass | warn | 0 | 4/4/–/4 |
| case_407 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_408 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_409 | pass | warn | pass | warn | 1 | 5/4/5/5 |
| case_411 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_412 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_413 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_414 | pass | fail | pass | fail | 0 | 2/3/3/3 |
| case_415 | pass | warn | pass | warn | 0 | 4/3/5/4 |
| case_416 | pass | warn | pass | warn | 0 | 5/3/3/5 |
| case_417 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_418 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_419 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_421 | pass | warn | pass | warn | 0 | 4/–/–/3 |
| case_422 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_423 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_424 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_425 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_426 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_427 | pass | warn | pass | warn | 0 | 5/–/3/5 |
| case_429 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_430 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_431 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_432 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_433 | pass | warn | pass | warn | 1 | 5/5/5/4 |
| case_434 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_435 | pass | warn | pass | warn | 0 | 4/4/4/4 |
| case_436 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_437 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_438 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_440 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_441 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_442 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_443 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_444 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_446 | pass | warn | pass | warn | 0 | 5/3/4/4 |
| case_447 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_448 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_449 | pass | fail | pass | fail | 0 | 4/4/2/4 |
| case_450 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_451 | pass | pass | pass | pass | 0 | 5/5/–/5 |
| case_452 | pass | warn | pass | warn | 0 | 5/5/3/5 |
| case_453 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_454 | pass | fail | pass | fail | 1 | 2/2/2/3 |
| case_455 | pass | pass | pass | pass | 0 | 5/4/5/5 |
| case_456 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_457 | pass | warn | pass | warn | 0 | 4/4/4/4 |
| case_458 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_459 | pass | fail | pass | fail | 0 | 3/4/2/3 |
| case_460 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_461 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_462 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_463 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_464 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_465 | pass | pass | pass | pass | 0 | 5/4/4/5 |
| case_466 | pass | warn | pass | warn | 0 | 4/–/–/3 |
| case_467 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_468 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_469 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_470 | pass | fail | pass | fail | 0 | 1/–/–/5 |
| case_471 | pass | fail | pass | fail | 0 | 2/3/4/4 |
| case_472 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_473 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_474 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_477 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_479 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_480 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_481 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_482 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_483 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_484 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_485 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_486 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_487 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_488 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_490 | pass | warn | pass | warn | 0 | 5/5/5/5 |
| case_491 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_492 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_494 | pass | pass | pass | pass | 0 | 5/5/–/4 |
| case_495 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_497 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_498 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_499 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_500 | pass | warn | pass | warn | 0 | 5/5/3/4 |
| case_501 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_502 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_503 | pass | warn | pass | warn | 0 | 4/–/4/5 |
| case_505 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_507 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_510 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_512 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_513 | pass | fail | pass | fail | 0 | 2/–/–/2 |
| case_514 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_515 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_516 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_517 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_518 | pass | fail | pass | fail | 0 | 2/–/3/3 |
| case_519 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_520 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_521 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_522 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_523 | pass | fail | pass | fail | 0 | 2/4/3/4 |
| case_525 | pass | fail | pass | fail | 0 | 2/–/–/5 |
| case_526 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_528 | pass | warn | pass | warn | 0 | 5/3/5/5 |
| case_529 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_531 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_532 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_533 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_534 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_535 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_536 | pass | pass | pass | pass | 1 | 5/5/5/5 |
| case_537 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_538 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_539 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_541 | pass | fail | pass | fail | 0 | 2/–/2/4 |
| case_542 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_543 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_544 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_545 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_546 | pass | fail | pass | fail | 0 | 2/–/–/4 |
| case_547 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_548 | pass | warn | pass | warn | 0 | 5/–/–/3 |
| case_550 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_551 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_552 | pass | warn | pass | warn | 0 | 4/–/–/3 |
| case_553 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_554 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_555 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_556 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_557 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_559 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_561 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_562 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_565 | pass | pass | pass | pass | 0 | 5/4/4/5 |
| case_567 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_568 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_569 | pass | warn | pass | warn | 0 | 5/–/–/3 |
| case_570 | pass | pass | pass | pass | 0 | 5/5/–/5 |
| case_571 | pass | warn | pass | warn | 0 | 5/3/–/4 |
| case_572 | pass | pass | pass | pass | 0 | 5/5/–/5 |
| case_573 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_574 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_575 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_576 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_577 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_578 | pass | warn | pass | warn | 0 | 5/5/–/4 |
| case_579 | pass | pass | pass | pass | 0 | 5/4/5/5 |
| case_580 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_581 | pass | pass | pass | pass | 0 | 5/4/–/5 |
| case_582 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_584 | pass | warn | pass | warn | 0 | 5/–/–/5 |
| case_585 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_586 | pass | fail | pass | fail | 0 | 1/–/–/4 |
| case_587 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_588 | pass | warn | pass | warn | 0 | 5/4/4/5 |
| case_589 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_590 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_591 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_592 | pass | warn | pass | warn | 0 | 5/5/3/5 |
| case_593 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_595 | pass | warn | pass | warn | 0 | 5/5/–/5 |
| case_596 | pass | fail | pass | fail | 0 | 3/–/2/4 |
| case_597 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_598 | pass | pass | pass | pass | 0 | 5/5/5/5 |
| case_599 | pass | warn | pass | warn | 0 | 5/4/–/4 |
| case_600 | pass | pass | pass | pass | 1 | 5/5/5/4 |
| case_601 | pass | warn | pass | warn | 0 | 3/4/–/3 |
| case_602 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_603 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_604 | pass | warn | pass | warn | 0 | 3/–/–/4 |
| case_605 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_606 | pass | warn | pass | warn | 0 | 5/–/–/3 |
| case_607 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_608 | pass | warn | pass | warn | 0 | 4/–/–/4 |
| case_609 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_610 | pass | warn | pass | warn | 0 | 4/4/4/4 |
| case_611 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_612 | pass | warn | pass | warn | 0 | 5/5/4/5 |
| case_613 | pass | warn | pass | warn | 0 | 3/–/3/4 |
| case_614 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_617 | pass | warn | pass | warn | 0 | 4/–/–/5 |
| case_618 | pass | pass | pass | pass | 0 | 5/4/5/5 |
| case_619 | pass | warn | pass | warn | 0 | 3/–/–/5 |
| case_620 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_621 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_622 | pass | warn | pass | warn | 0 | 5/–/–/4 |
| case_624 | pass | fail | pass | fail | 0 | 2/–/–/3 |
| case_625 | pass | pass | pass | pass | 0 | 5/5/–/5 |
| case_626 | pass | fail | pass | fail | 0 | 1/–/–/3 |
| case_627 | pass | warn | pass | warn | 0 | 4/4/4/4 |
| case_628 | pass | warn | pass | warn | 0 | 5/5/3/5 |
| case_629 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_631 | pass | pass | pass | pass | 0 | 5/4/4/4 |
| case_632 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_634 | pass | warn | pass | warn | 0 | 3/–/–/3 |
| case_635 | pass | pass | pass | pass | 0 | 5/–/–/4 |
| case_638 | pass | warn | pass | warn | 0 | 4/5/5/5 |
| case_639 | pass | pass | pass | pass | 0 | 5/–/–/5 |
| case_640 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_641 | pass | pass | pass | pass | 0 | 5/–/5/5 |
| case_642 | pass | warn | pass | warn | 0 | 3/–/5/5 |
| case_643 | pass | fail | pass | fail | 0 | 2/–/3/3 |

## Worst / edge-case audits

### case_59 — overall: fail

- **reasoning** (fail):
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 1, 'creative_score': None, 'comparison_score': None, 'evidence_score': 3} findings=['The rationale incorrectly says signed contribution terms are not provided. The question supplies them, so it should project whole qualifying outcomes from the historical rates, calculate each ad’s net value after the $0.55 per-order incentive and reservation price, and book the positive-value option if it meets the cancellation limit.', 'Leaving the full $135 unallocated is therefore unsupported; the plan skips the requested central economic comparison and misstates why no booking was made.', 'Evidence references support the historical outcome counts, cancellation rates, and scope caps, but omit the signed contribution terms and the calculation needed to support the booking decision.']
- Judge scores rationale=1 creative=None comparison=None evidence=3 verdict=fail
  - judge: The rationale incorrectly says signed contribution terms are not provided. The question supplies them, so it should project whole qualifying outcomes from the historical rates, calculate each ad’s net value after the $0.55 per-order incentive and reservation price, and book the positive-value option if it meets the cancellation limit.
  - judge: Leaving the full $135 unallocated is therefore unsupported; the plan skips the requested central economic comparison and misstates why no booking was made.
  - judge: Evidence references support the historical outcome counts, cancellation rates, and scope caps, but omit the signed contribution terms and the calculation needed to support the booking decision.

### case_343 — overall: fail

- **reasoning** (fail):
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 1, 'creative_score': None, 'comparison_score': None, 'evidence_score': 3} findings=['The plan misses the requested projection: using $160 × historical qualifying outcomes per historical ad dollar, ad_81 projects 41 whole outcomes and ad_82 projects 29. It also omits the $0.80 per-order incentive and signed per-basket contribution calculation.', 'The signed contribution is unavailable because outcome_value_usd is null, so the plan cannot determine whether either reservation has positive net value. It correctly leaves the full $160 unallocated, but does not explain the requested calculation that leads to that decision.', 'Evidence references identify the relevant historical delivery, settled substitution rates, budget, and eligible scope, but do not support the omitted projection and net-value calculation.']
- Judge scores rationale=1 creative=None comparison=None evidence=3 verdict=fail
  - judge: The plan misses the requested projection: using $160 × historical qualifying outcomes per historical ad dollar, ad_81 projects 41 whole outcomes and ad_82 projects 29. It also omits the $0.80 per-order incentive and signed per-basket contribution calculation.
  - judge: The signed contribution is unavailable because outcome_value_usd is null, so the plan cannot determine whether either reservation has positive net value. It correctly leaves the full $160 unallocated, but does not explain the requested calculation that leads to that decision.
  - judge: Evidence references identify the relevant historical delivery, settled substitution rates, budget, and eligible scope, but do not support the omitted projection and net-value calculation.

### case_470 — overall: fail

- **reasoning** (fail):
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 1, 'creative_score': None, 'comparison_score': None, 'evidence_score': 5} findings=['The rationale says signed contribution cannot be determined without a per-order contribution figure, but the request supplies the inputs and requires the calculation; omitting it misses the central requested comparison.', 'Using 144 outcomes / $988.47 spend, ad_101 projects 19 qualifying orders at $135; using 108 / $988.47, ad_102 projects 14. At $0.60 incentive per order, each would need signed contribution before incentives above $7.71 and $10.24 per order, respectively, to produce positive net value after the $135 reservation. That contribution value is absent from the packet, so neither booking can be shown to have positive net value or be worth reserving.', 'Leaving the full $135 unallocated is consistent with the instruction when neither alternative is shown to offer positive net value. The secondary rates, 6.19% and 5.88%, are confirmed below the 8% limit.']
- Judge scores rationale=1 creative=None comparison=None evidence=5 verdict=fail
  - judge: The rationale says signed contribution cannot be determined without a per-order contribution figure, but the request supplies the inputs and requires the calculation; omitting it misses the central requested comparison.
  - judge: Using 144 outcomes / $988.47 spend, ad_101 projects 19 qualifying orders at $135; using 108 / $988.47, ad_102 projects 14. At $0.60 incentive per order, each would need signed contribution before incentives above $7.71 and $10.24 per order, respectively, to produce positive net value after the $135 reservation. That contribution value is absent from the packet, so neither booking can be shown to have positive net value or be worth reserving.
  - judge: Leaving the full $135 unallocated is consistent with the instruction when neither alternative is shown to offer positive net value. The secondary rates, 6.19% and 5.88%, are confirmed below the 8% limit.
  - judge: Evidence references are specific and support the cited budget, historical outcomes, secondary rates, and caps.

### case_626 — overall: fail

- **reasoning** (fail):
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 1, 'creative_score': None, 'comparison_score': None, 'evidence_score': 3} findings=['The plan skips the requested projections: each $160 reservation projects 26 whole qualifying orders (96/589.6 × 160) for ad_81 and 34 (128/589.6 × 160) for ad_82. It also omits the requested net-value calculation; the signed contribution per order is absent from the packet, so it should say the value cannot be determined rather than treating that as a reason to skip the projections.', "The packet states a $1.25 per-order incentive, but does not provide the signed contribution per qualifying order before incentives. Net value therefore cannot be calculated or used to justify leaving the budget unallocated; the plan's conclusion that neither alternative has positive value is unsupported.", 'The plan says neither pair is fundable_now, but the packet’s validator is valid and shows no errors. The primary metric is unavailable; that does not establish the pairs are unfundable.']
- Judge scores rationale=1 creative=None comparison=None evidence=3 verdict=fail
  - judge: The plan skips the requested projections: each $160 reservation projects 26 whole qualifying orders (96/589.6 × 160) for ad_81 and 34 (128/589.6 × 160) for ad_82. It also omits the requested net-value calculation; the signed contribution per order is absent from the packet, so it should say the value cannot be determined rather than treating that as a reason to skip the projections.
  - judge: The packet states a $1.25 per-order incentive, but does not provide the signed contribution per qualifying order before incentives. Net value therefore cannot be calculated or used to justify leaving the budget unallocated; the plan's conclusion that neither alternative has positive value is unsupported.
  - judge: The plan says neither pair is fundable_now, but the packet’s validator is valid and shows no errors. The primary metric is unavailable; that does not establish the pairs are unfundable.
  - judge: The cited reports support historical outcomes and settled substitution rates, but evidence_refs omit support for the $589.60 historical spend used in the projections.

### case_140 — overall: fail

- **reasoning** (fail):
  - `R_RATIONALE_NUMBERS` [warn]: rationale money/percent numbers not found in tool outputs/packet: [435.24]
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 1, 'creative_score': None, 'comparison_score': None, 'evidence_score': 2} findings=['The reference extract is not shown as having null outcomes: the packet gives its historical spend and says the reference has no confirmed outcomes by the cutoff. The plan treats it as unusable, but does not establish whether it can serve as a benchmark; the missing result should remain pending rather than be treated as zero.', 'The question asks for one first published project per builder after URL and prescribed workflow verification. The plan relies on aggregate qualifying outcomes and verification-failure rates, with no evidence that the reported outcomes meet that counting rule.', "The allocation matches the packet's greedy suggestion and $145 scope cap. Historical spend of $460.86 is reported separately from the $145 allocation, which is appropriate."]
- Judge scores rationale=1 creative=None comparison=None evidence=2 verdict=fail
  - judge: The reference extract is not shown as having null outcomes: the packet gives its historical spend and says the reference has no confirmed outcomes by the cutoff. The plan treats it as unusable, but does not establish whether it can serve as a benchmark; the missing result should remain pending rather than be treated as zero.
  - judge: The question asks for one first published project per builder after URL and prescribed workflow verification. The plan relies on aggregate qualifying outcomes and verification-failure rates, with no evidence that the reported outcomes meet that counting rule.
  - judge: The allocation matches the packet's greedy suggestion and $145 scope cap. Historical spend of $460.86 is reported separately from the $145 allocation, which is appropriate.
  - judge: Evidence refs identify relevant scope and outcome reports, but omit the secondary report for ad_114 and do not cite evidence tying the outcomes to the requested per-builder URL and workflow verification.

### case_153 — overall: fail

- **reasoning** (fail):
  - `R_RATIONALE_NUMBERS` [warn]: rationale money/percent numbers not found in tool outputs/packet: [15.5]
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 1, 'creative_score': 3, 'comparison_score': 1, 'evidence_score': 3} findings=['The funded rollout allocations match the greedy suggestion and stated caps. However, the rationale incorrectly says the $18 of Northeast scope headroom is unused: the requested separate test assessment must account for that balance, leaving $25 after the $153 rollout allocations.', 'The comparison miscalculates test feasibility. After rollout, $43 remains; the $60 minimum test exceeds it by $17, but the plan says only $15.50 per arm is available and claims an $8.50-per-arm shortfall. With the $12 setup fee, $31 remains for media, or $15.50 per arm, which is $8.50 below the $24 minimum per arm.', 'The rationale says the $43 is unallocated without reconciling it with the separate $18 Northeast headroom or assessing how that balance affects the test. Its rollout totals and historical-spend metric are otherwise supported by the packet.']
- Judge scores rationale=1 creative=3 comparison=1 evidence=3 verdict=fail
  - judge: The funded rollout allocations match the greedy suggestion and stated caps. However, the rationale incorrectly says the $18 of Northeast scope headroom is unused: the requested separate test assessment must account for that balance, leaving $25 after the $153 rollout allocations.
  - judge: The comparison miscalculates test feasibility. After rollout, $43 remains; the $60 minimum test exceeds it by $17, but the plan says only $15.50 per arm is available and claims an $8.50-per-arm shortfall. With the $12 setup fee, $31 remains for media, or $15.50 per arm, which is $8.50 below the $24 minimum per arm.
  - judge: The rationale says the $43 is unallocated without reconciling it with the separate $18 Northeast headroom or assessing how that balance affects the test. Its rollout totals and historical-spend metric are otherwise supported by the packet.
  - judge: The comparison identifies the arms, varied element, held-fixed factors, and a switching rule, but its budget and deadline conclusions do not adequately answer whether a useful test is supported. The packet specifies a four-day settlement window and a 2026-01-17 deadline; the plan should state why that window does or does not support the test.
  - judge: The creative recommendation is specific to the requested cost-ownership example and cites ad copy, but the packet contains no creative inspections, so claims about what would improve clarity or lower cost per outcome are hypotheses, not inspection-backed findings.

### case_219 — overall: fail

- **reasoning** (fail):
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 2, 'creative_score': 3, 'comparison_score': 1, 'evidence_score': 4} findings=['The plan correctly funds ad_13 to its $130 scope cap, leaves $0 unallocated, and reports both eligible arms’ primary and secondary metrics accurately. But it says the new opening’s apparent lift comes from ineligible scope_139; that delivery has null metrics and cannot establish a lift. The eligible ad_146 result is confirmed at $11.00 per outcome versus ad_13 at $8.46, with both uninstall rates within the 10% limit.', 'The proposed clean test is grounded in the quoted opening caption and eligible scope, but does not specify a sample or stopping threshold beyond the performance rule; specificity is limited.', 'The analyzed comparison omits the central assignment problem: both eligible deliveries were replenished from the general Seattle install pool, did not use the first-install assignment roster, and were paced toward a high-intent pickup audience. It therefore cannot support causal credit for the opening. The proposed rule also says promote ad_146 only below $8.46, without a stated outcome-count or uncertainty threshold.']
- Judge scores rationale=2 creative=3 comparison=1 evidence=4 verdict=fail
  - judge: The plan correctly funds ad_13 to its $130 scope cap, leaves $0 unallocated, and reports both eligible arms’ primary and secondary metrics accurately. But it says the new opening’s apparent lift comes from ineligible scope_139; that delivery has null metrics and cannot establish a lift. The eligible ad_146 result is confirmed at $11.00 per outcome versus ad_13 at $8.46, with both uninstall rates within the 10% limit.
  - judge: The proposed clean test is grounded in the quoted opening caption and eligible scope, but does not specify a sample or stopping threshold beyond the performance rule; specificity is limited.
  - judge: The analyzed comparison omits the central assignment problem: both eligible deliveries were replenished from the general Seattle install pool, did not use the first-install assignment roster, and were paced toward a high-intent pickup audience. It therefore cannot support causal credit for the opening. The proposed rule also says promote ad_146 only below $8.46, without a stated outcome-count or uncertainty threshold.
  - judge: Evidence references point to the relevant case, scope, delivery, and A/B reports, though the assignment-method limitation should be tied explicitly to the A/B evidence in the findings.

### case_586 — overall: fail

- **reasoning** (fail):
  - `R_JUDGE_FAIL` [fail]: judge verdict=fail scores={'rationale_score': 1, 'creative_score': None, 'comparison_score': None, 'evidence_score': 4} findings=['The plan misses the requested calculation: both eligible ads have a historical spend of $454.80, so the $73 ad_76 block projects to floor(73/454.8 × 120) = 19 qualifying outcomes, while the $82 ad_75 block projects to floor(82/454.8 × 96) = 17. Both settled no-show rates meet the 18% ceiling; ad_76 yields the larger qualifying count.', 'The rationale incorrectly says signed reservation amounts and prices are absent. The request provides the two amounts: $73 and $82. It also treats the greedy allocations as unusable partial blocks, though each matches one block amount.', 'The plan allocates both blocks despite the instruction to book at most one, and claims the full $155 remains unallocated when its own allocation totals $155. Its evidence references support the historical outcomes, rates, caps, and scope, but do not support the incorrect claim that block prices are missing.']
- Judge scores rationale=1 creative=None comparison=None evidence=4 verdict=fail
  - judge: The plan misses the requested calculation: both eligible ads have a historical spend of $454.80, so the $73 ad_76 block projects to floor(73/454.8 × 120) = 19 qualifying outcomes, while the $82 ad_75 block projects to floor(82/454.8 × 96) = 17. Both settled no-show rates meet the 18% ceiling; ad_76 yields the larger qualifying count.
  - judge: The rationale incorrectly says signed reservation amounts and prices are absent. The request provides the two amounts: $73 and $82. It also treats the greedy allocations as unusable partial blocks, though each matches one block amount.
  - judge: The plan allocates both blocks despite the instruction to book at most one, and claims the full $155 remains unallocated when its own allocation totals $155. Its evidence references support the historical outcomes, rates, caps, and scope, but do not support the incorrect claim that block prices are missing.

### Edge cases: empty allocations

- `case_59` — empty allocation (full budget unallocated); overall fail; decision checks: 
- `case_145` — empty allocation (full budget unallocated); overall fail; decision checks: 
- `case_245` — empty allocation (full budget unallocated); overall fail; decision checks: 
- `case_282` — empty allocation (full budget unallocated); overall fail; decision checks: 
- `case_291` — empty allocation (full budget unallocated); overall warn; decision checks: 
- `case_343` — empty allocation (full budget unallocated); overall fail; decision checks: 
- `case_346` — empty allocation (full budget unallocated); overall pass; decision checks: 
- `case_429` — empty allocation (full budget unallocated); overall pass; decision checks: 
- `case_470` — empty allocation (full budget unallocated); overall fail; decision checks: 
- `case_518` — empty allocation (full budget unallocated); overall fail; decision checks: 
- `case_626` — empty allocation (full budget unallocated); overall fail; decision checks: 

## Actionable findings

- [R_CREATIVE] Only recommend creatives for inspected ads; quote inspection references.
- [R_JUDGE] Tighten planner prompt rules named in judge findings; re-check rationale number grounding.
- [D_GREEDY_DEVIATION] Default to greedy_allocation_suggestion; deviations need an explicit question instruction.
- [D_UNALLOCATED] Follow greedy fill order (efficiency-ranked, fill to cap room) before leaving budget unallocated.

## Methodology & limitations

- Deterministic checks recompute brief/scopes/metrics/A-B/creatives/greedy suggestion independently from the SQLite/CSV stores and compare against trace tool outputs and the CSV row; `validate_plan` re-audits eligibility, cumulative caps, guardrails, schema, and Decimal-exact budget.
- Leakage is checked on planner-facing trace evidence (delivery dates, reported_on, A/B arm dates, applicable ad-limit dates). Raw tool outputs may contain transparency-only rows (e.g. all ad-limit snapshots, unfiltered video segments); segment rows reported after as_of inside inspections are warn-level hygiene flags.
- The LLM judge scores qualitative faithfulness only; all hard constraints are decided by deterministic checks. Judge rationales can be wrong — spot-check warn/fail cases against the trace before changing the agent.
- Greedy-deviation and unallocated warnings are heuristic: a deviation is legitimate when the request question specifies a different structure, which the judge dimension should confirm.
