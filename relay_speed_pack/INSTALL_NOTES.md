# 启用清单（路线 B，需人审）

1. 备份：
   cp .github/workflows/relay-to-gitee.yml archive/relay-to-gitee.yml.bak
   cp scripts/gitee_relay.py archive/gitee_relay.py.bak
   cp scripts/relay_catcher.py archive/relay_catcher.py.bak

2. 放新脚本：
   cp relay_speed_pack/gitee_relay_batch.py scripts/
   （依赖同目录 relay_contract.py，现网已有）

3. workflow 最小 diff：
   + concurrency:
   +   group: relay-${{ github.ref }}
   +   cancel-in-progress: false
     jobs.relay.outputs 增加 ids: ${{ steps.append.outputs.ids }}
     - name: Append command to Gitee queue
   -   run: python3 scripts/gitee_relay.py
   +   run: python3 scripts/gitee_relay_batch.py
     - name: Catch MI9 receipt (live, 4.py untouched)
   -   RELAY_ID: ${{ steps.append.outputs.id }}
   +   RELAY_ID: ${{ steps.append.outputs.id }}
   +   CATCH_IDS: ${{ steps.append.outputs.ids }}
   （catcher 需支持 CATCH_IDS 逗号列表，命中一条写一条 receipts/<id>.json）

4. 发车：
   python3 relay_speed_pack/batch_client.py send-batch \
     --command "echo A" --command "echo B" --command "echo C"
   python3 relay_speed_pack/batch_client.py wait-batch --ids <ids from Step Summary>

5. 零改动并发（已可用，无需上面任何步骤）：
   python3 yuanbao_client.py send --command \
     '(echo A) & (echo B) & (echo C) & wait'

回滚：workflow 的 run: 指回 scripts/gitee_relay.py、删 concurrency 即可。
队列格式与 4.py 全程不变。
